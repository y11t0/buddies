//! Signing in through the company's identity provider, for `buddies login`.
//!
//! A server set up for it is an OAuth authorization server. This is a public
//! client of it: it registers itself and sends the browser to the server,
//! which sends it on to the identity provider. The answer comes back to a
//! port of this machine, and PKCE ties it to this run of the command.

use std::error::Error;
use std::io::{self, BufRead, BufReader, Write};
use std::net::{TcpListener, TcpStream};
use std::thread;
use std::time::{Duration, Instant};

use base64::Engine;
use base64::engine::general_purpose::URL_SAFE_NO_PAD;
use serde::Deserialize;
use serde_json::json;
use sha2::{Digest, Sha256};
use ureq::Agent;
use url::Url;

use crate::api::CLIENT;

type Failure = Box<dyn Error>;

/// How long a person has to sign in once the browser has opened.
const PATIENCE: Duration = Duration::from_secs(5 * 60);
/// The server has yet to say whether this person is a member, so the page does not say they are in.
const ANSWERED: &str = "Buddies has your answer. Close this tab and go back to the terminal.";
const NOT_SIGNED_IN: &str = "Buddies could not sign you in. The terminal says why.";

/// Where the server takes registrations, sign-ins and the codes they end in.
#[derive(Deserialize)]
pub struct Offer {
    registration_endpoint: String,
    authorization_endpoint: String,
    token_endpoint: String,
}

#[derive(Deserialize)]
struct Registered {
    client_id: String,
}

/// The server's answer to the code: a member's token, or why there is none.
#[derive(Deserialize)]
struct Answer {
    access_token: Option<String>,
    error_description: Option<String>,
}

/// An agent for the requests of a sign-in, which wait on the identity provider.
pub fn agent() -> Agent {
    let config = Agent::config_builder().timeout_global(Some(Duration::from_secs(30)));
    config.user_agent(CLIENT).build().into()
}

/// How the server signs people in; nothing from a server that only takes tokens.
pub fn offered(agent: &Agent, server: &str) -> Option<Offer> {
    let url = format!("{server}/.well-known/oauth-authorization-server");
    agent.get(url).call().ok()?.body_mut().read_json().ok()
}

/// Sign the person at this machine in through their browser, and return what
/// the server gives a member for it: a token of their own, like the one
/// `buddies-server member add` prints. `show` is given the page to open, for
/// a machine whose browser we cannot start.
pub fn through_browser(
    agent: &Agent,
    offer: &Offer,
    show: impl Fn(&str),
) -> Result<String, Failure> {
    let listener = TcpListener::bind("127.0.0.1:0")?;
    let back = format!(
        "http://127.0.0.1:{}/callback",
        listener.local_addr()?.port()
    );
    let ask = json!({
        "client_name": "buddies", "redirect_uris": [back], "grant_types": ["authorization_code"],
        "response_types": ["code"], "token_endpoint_auth_method": "none",
    });
    let registered = agent.post(&offer.registration_endpoint).send_json(ask)?;
    let client: Registered = registered.into_body().read_json()?;

    let (verifier, state) = (random()?, random()?);
    let challenge = URL_SAFE_NO_PAD.encode(Sha256::digest(&verifier));
    let page = Url::parse_with_params(
        &offer.authorization_endpoint,
        [
            ("response_type", "code"),
            ("client_id", &client.client_id),
            ("redirect_uri", &back),
            ("code_challenge", &challenge),
            ("code_challenge_method", "S256"),
            ("state", &state),
        ],
    )?;
    show(page.as_str());
    open::that(page.as_str()).ok();

    let code = answer(&listener, &state)?;
    let form = [
        ("grant_type", "authorization_code"),
        ("code", &code),
        ("redirect_uri", &back),
        ("client_id", &client.client_id),
        ("code_verifier", &verifier),
    ];
    // A refusal says why in its body, which is lost if the status is taken as an error.
    let exchange = agent.post(&offer.token_endpoint).config();
    let exchange = exchange.http_status_as_error(false).build();
    let answer: Answer = exchange.send_form(form)?.into_body().read_json()?;
    let refused = || {
        answer
            .error_description
            .unwrap_or("the server gave no token".into())
    };
    answer.access_token.ok_or_else(|| refused().into())
}

/// Wait for the browser to come back with the code.
fn answer(listener: &TcpListener, state: &str) -> Result<String, Failure> {
    listener.set_nonblocking(true)?;
    let deadline = Instant::now() + PATIENCE;
    loop {
        match listener.accept() {
            Ok((stream, _)) => {
                if let Some(outcome) = received(stream, state) {
                    return outcome;
                }
            }
            Err(error) if error.kind() == io::ErrorKind::WouldBlock => {
                if Instant::now() > deadline {
                    return Err("nobody signed in within five minutes".into());
                }
                thread::sleep(Duration::from_millis(100));
            }
            Err(error) => return Err(error.into()),
        }
    }
}

/// One request from the browser: the code, why there is none, or nothing for
/// a request that is not the answer.
fn received(stream: TcpStream, state: &str) -> Option<Result<String, Failure>> {
    stream.set_nonblocking(false).ok()?;
    stream.set_read_timeout(Some(Duration::from_secs(5))).ok()?;
    let mut line = String::new();
    BufReader::new(&stream).read_line(&mut line).ok()?;
    let outcome = outcome(line.split_whitespace().nth(1)?, state);
    let (status, text) = match &outcome {
        Some(Ok(_)) => ("200 OK", ANSWERED),
        Some(Err(_)) => ("400 Bad Request", NOT_SIGNED_IN),
        None => ("404 Not Found", ""),
    };
    let page = format!(
        "HTTP/1.1 {status}\r\nContent-Type: text/plain; charset=utf-8\r\n\
         Content-Length: {}\r\nConnection: close\r\n\r\n{text}",
        text.len()
    );
    (&stream).write_all(page.as_bytes()).ok();
    outcome
}

/// What the path the browser asked for says, if it is the answer to this sign-in.
fn outcome(target: &str, state: &str) -> Option<Result<String, Failure>> {
    let asked = Url::parse(&format!("http://127.0.0.1{target}")).ok()?;
    if asked.path() != "/callback" {
        return None;
    }
    let field = |name: &str| {
        let mut pairs = asked.query_pairs();
        pairs
            .find(|(key, _)| key == name)
            .map(|(_, value)| value.into_owned())
    };
    if field("state").as_deref() != Some(state) {
        return Some(Err("the answer was not to this sign-in; try again".into()));
    }
    Some(
        match (field("code"), field("error_description").or(field("error"))) {
            (Some(code), _) => Ok(code),
            (None, why) => Err(why
                .unwrap_or_else(|| "the server sent no code".into())
                .into()),
        },
    )
}

/// 32 random bytes, in letters that can go in a URL.
fn random() -> Result<String, Failure> {
    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes).map_err(|error| error.to_string())?;
    Ok(URL_SAFE_NO_PAD.encode(bytes))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_the_answer_to_this_sign_in_is_taken() {
        let code = outcome("/callback?code=abc&state=s1", "s1");
        assert_eq!(code.unwrap().unwrap(), "abc");
        assert!(outcome("/favicon.ico", "s1").is_none());

        let other = outcome("/callback?code=abc&state=s2", "s1");
        assert!(
            other
                .unwrap()
                .unwrap_err()
                .to_string()
                .contains("not to this sign-in")
        );
        let refused = "/callback?error=access_denied&error_description=not%20a%20member&state=s1";
        let refused = outcome(refused, "s1");
        assert_eq!(refused.unwrap().unwrap_err().to_string(), "not a member");
    }

    #[test]
    fn the_browser_is_answered_and_the_code_comes_back() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let browser = thread::spawn(move || {
            let mut stream = TcpStream::connect(("127.0.0.1", port)).unwrap();
            let request = "GET /callback?code=abc&state=s1 HTTP/1.1\r\nHost: x\r\n\r\n";
            stream.write_all(request.as_bytes()).unwrap();
            let mut page = String::new();
            io::Read::read_to_string(&mut stream, &mut page).unwrap();
            page
        });

        assert_eq!(answer(&listener, "s1").unwrap(), "abc");
        let page = browser.join().unwrap();
        assert!(page.starts_with("HTTP/1.1 200 OK") && page.ends_with(ANSWERED));
    }

    #[test]
    fn two_random_values_differ_and_fit_in_a_url() {
        let (one, two) = (random().unwrap(), random().unwrap());
        assert!(one != two && one.len() == 43);
        assert!(
            one.chars()
                .all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_')
        );
    }
}

# Signing in with a company account

A member is whoever holds a token that `member add` printed. A server can also
let people sign in with the account they have at work, through any identity
provider that speaks OpenID Connect: Google Workspace, Okta, Microsoft Entra,
Keycloak and the like.

## Set it up

Register an application with the provider, of the kind that has a client secret
(often called a web application), and allow it the redirect URI
`<BUDDIES_URL>/auth/callback`. Then start the server with these set; `compose.yaml`
passes them on from your shell or from a `.env` file beside it:

```sh
BUDDIES_URL=https://buddies.acme.dev      # where browsers and agents reach the server
BUDDIES_OIDC_ISSUER=https://accounts.google.com
BUDDIES_OIDC_CLIENT_ID=...
BUDDIES_OIDC_CLIENT_SECRET=...
```

The issuer is the address whose `/.well-known/openid-configuration` describes the
provider. The server reads it when it starts and does not start without it.
`BUDDIES_URL` has to be https, except on localhost.

Say which address each member signs in with:

```sh
buddies-server member add ada --email ada@acme.dev
buddies-server member email grace grace@acme.dev    # for a member who is already there
```

Now `buddies login` opens the browser instead of asking for a token. Whoever signs
in is the member with their address. Someone the provider knows and you did not
add gets nothing, and so does an address the provider says nobody verified.

## What a sign-in gives

Signing in gives that machine a member token of its own, the kind `member add`
prints, and from there on nothing differs: the hook and the agents use the token
that `login` saved. It follows that:

- A token does not end when the provider's session does. Removing someone at the
  provider stops them from signing in again; `buddies-server member block NAME`
  is what stops the tokens they have.
- `buddies-server member token NAME` replaces every token a member has with one
  new one, for a lost laptop or a token that got out.
- `buddies login --token` still takes a pasted token, and so does piped input,
  for a machine without a browser.
- An MCP client that can sign in by itself (OAuth) may do so against the same
  server. The answer is sent only to localhost, so it has to run on the machine
  of whoever signs in.

The provider is asked for `openid` and `email` and nothing else. Entra does not
say whether an address is verified; give it your own tenant's issuer
(`https://login.microsoftonline.com/TENANT_ID/v2.0`), where the addresses are
your directory's.

## What it has been tried with

So far this has been run against a stand-in provider only: by the tests, and by
hand with `buddies login`. It has not been run against Google, Okta or Entra
themselves yet.

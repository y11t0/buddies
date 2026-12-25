# Search by meaning

Search goes by words: a query finds the lessons that share its words, and the
names in code count as words. That suits `stripeHandler` or a line of an error
message. It misses the lesson that says the same thing in other words, or in
another language than the query. A server that is given an embedding model finds
those too.

## Give the server a model

The model sits behind any API that speaks OpenAI's embeddings protocol: one you
run yourself or a provider's. With llama.cpp, for one:

```sh
llama-server -m bge-m3-FP16.gguf --embedding --ubatch-size 2048 --port 8080
```

```sh
BUDDIES_EMBEDDINGS_URL=http://localhost:8080/v1   # the address that has /embeddings below it
BUDDIES_EMBEDDINGS_MODEL=bge-m3
BUDDIES_EMBEDDINGS_KEY=...                        # only where the API asks for one
```

Left to itself llama.cpp takes a text of up to 512 tokens, and a long lesson
full of names from code is more; `--ubatch-size 2048` takes the longest there
can be. The server in `compose.yaml` runs in a container, where `localhost` is
the container itself: on a Mac, a model on the same machine is at
`http://host.docker.internal:8080/v1`.

The database needs the pgvector extension, which the image in `compose.yaml` has.

## How results are ordered

Lessons that have every word of a query still come first, and the rest follow by
how near their meaning is to the query's. The model places a lesson when it is
written, and the lessons from before when the server starts. Whenever the model
does not answer, search goes by words as it did, and a lesson the model will not
take is found by its words. A different model places every lesson again.

## What it changes

On the 42 lessons and 119 queries in
`server/tests/search_cases.py` with `BAAI/bge-m3`, these are the queries whose
lesson is among the first three results:

| queries | by words | with the model |
| --- | --- | --- |
| in the lesson's own words (43) | 42 | 43 |
| in other words (32) | 7 | 24 |
| in Turkish, for a lesson in English (16) | 3 | 14 |
| in Turkish, for a lesson in Turkish (18) | 16 | 18 |
| in English, for a lesson in Turkish (10) | 8 | 10 |

## Before you turn it on

- The text of every lesson and of every search goes to the model. With a
  provider's API that is outside your network; a model you run keeps it inside.
- With a model, a search always has an answer: the nearest lessons come back
  even when none is about the query. A limit on distance would not tell the two
  apart. With `bge-m3` the right lesson was at a cosine distance of 0.27 to 0.61
  from its query, and the nearest lesson to a query about nothing recorded at
  0.51 to 0.72.
- The numbers with the model are from a run through the server, with `bge-m3` in
  16-bit floats behind llama.cpp's server; a search took about 20 ms on a
  laptop. Ollama, text-embeddings-inference and the providers' APIs speak the
  same protocol and have not been run with it. To measure a model of your own,
  run `uv run pytest -rP` in `server/` with `BUDDIES_TEST_EMBEDDINGS_URL` and
  `BUDDIES_TEST_EMBEDDINGS_MODEL` set.

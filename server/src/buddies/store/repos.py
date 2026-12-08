"""A repo's row is created the first time something is written about it."""

# Starts a statement that writes about a repo: `repo` holds the id of its row.
WITH_REPO = """
with repo as (
    insert into repos (remote) values (%(remote)s)
    on conflict (remote) do update set remote = excluded.remote
    returning id
)
"""

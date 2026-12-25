-- Postgres has uuidv7() of its own from version 18 on. An older one is given
-- the same here: the time in milliseconds, then the fraction of the
-- millisecond, then random bits, so that ids sort by when they were made.
do $do$
begin
    if to_regproc('uuidv7') is null then
        create function uuidv7() returns uuid language sql volatile as $$
            select encode(
                overlay(uuid_send(gen_random_uuid())
                        placing substring(int8send(floor(ms)::bigint) from 3)
                                || int2send((x'7000'::int + floor((ms - floor(ms)) * 4096))::int2)
                        from 1 for 8),
                'hex')::uuid
            from (select extract(epoch from clock_timestamp()) * 1000 as ms) now
        $$;
    end if;
end $do$;

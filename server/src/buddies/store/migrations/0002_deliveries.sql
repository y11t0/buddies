-- That a lesson was given to an agent of a member other than its author,
-- counted once a day for each member. It is here to tell whether lessons get
-- anywhere, and nothing is decided by it.
create table deliveries (
    record_id uuid not null references records,
    member_id uuid not null references members,
    day date not null default current_date,
    primary key (record_id, member_id, day)
);

create index deliveries_recent on deliveries (day);

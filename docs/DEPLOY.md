# Deploying on Render

On Render choose *New > Blueprint* and pick this repository. `render.yaml` then creates the app and a Postgres database, and Render asks for `ADMIN_EMAIL` and for the keys you have. `ADMIN_PASSWORD`, which `simulate` needs, is generated and stands on the service's Environment page afterwards.

The rest of this page is about the free plan, which has three catches.

## The server sleeps

It stops after 15 minutes without a visitor and takes about a minute to start again. An open tab keeps it awake. Somebody who has been on the site before sees the last score at once, with a note that the server is waking up.

To keep it awake on days that matter, let a free monitor open `/api/health` every 10 minutes. That address is answered from memory, without the database or the AI, and leaves no line in the log. On [cron-job.org](https://cron-job.org) it goes like this:

1. *Create cronjob*, with the URL `https://<your-app>.onrender.com/api/health`.
2. Every 10 minutes, but only between 8:00 and 22:00 in your time zone.
3. Turn on the e-mail for failures, and the monitor is an alarm as well.

The first call of the day may fail, because it is the one that wakes the server. Turn the job off when the site no longer has to be ready.

GitHub Actions is not a good timer for this. Its schedule often runs hours late, and 100 runs a day would bury the test results.

## 750 hours a month

Render counts the hours of all free services in a workspace together and suspends every one of them when 750 are used up. A service that is awake day and night needs up to 744, so that only works if it is the only one. 15 hours a day come to 465.

## The database is deleted after 30 days

Everything in it goes too. This makes a backup, as a single file:

```sh
python scripts/copy_database.py "<external address of the database>" backup.db
```

With the two swapped, it fills a new and empty database at any host. On Render you first have to add your own network address under the database's *Access Control*. Take it out again afterwards.

Then set `DATABASE_URL` to the new address, just as the host shows it. Nobody has to log in again.

As a new home, [Supabase](https://supabase.com) fits better than Neon (use its *session pooler* address). Neon's 100 free compute hours a month last about 17 days for a match that never stops. The server keeps ten connections open, so there are twenty for a moment during a deploy. If the database allows fewer, it starts anyway.

## Or pay for a few weeks

Render's smallest paid plan doesn't sleep and has more processor. For the weeks that count, that is the simplest answer.

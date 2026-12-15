# Suscine notification ideas

The first lookup is one cinema and one calendar date in America/Santiago.
A movie filter can narrow it to one title. The browser confirms the date and
cinema before interpreting the schedule. A confirmed empty schedule is a
valid observation. An unknown or failed result leaves the previous state intact.

The local demo supports these watch preferences:

- **Specific date**. Check one selected calendar day. Hour filters can wait.
- **Date range**. Check each date in an inclusive window of 2 to 14 days.
  December 23–25 is a three-day example.
- **Any available date**. Check the dates the cinema currently publishes.

The demo accepts one cinema, multiple cinemas or all cinemas. Share each movie/cinema/date lookup across subscribers who need
it. Compare against the last successful observation and notify when a screening
is added. A listed screening can be sold out, so a future seat-availability
notification needs its own verified signal. Email delivery is manual. Recurring jobs are future work.

## Detect new showtimes locally

Use `suscine diff before.json after.json`. Read two
existing exports offline and print new screenings. Use one movie URL, cinema,
and Santiago date per comparison. A batch can contain several independent
comparisons. A movie omitted by the picker or a batch limit has no observation.

1. Use the first confirmed result as a baseline, including an explicit
   `no_screenings` result. Ignore failed, unknown, partial or older results.
2. Within that scope, compare local start time, format and language. Ignore
   row order, capture time, duration and seat availability. Identical screenings
   in different rooms can collide until we have room or session identifiers.
3. Report each added future screening once. For example, adding 21:30 to
   Gran Avenida's six Hunger Games times should produce one event. Reordering
   those six times or reading the same snapshot again should produce zero.
4. Defer cancellation and rescheduling alerts. Without stable session IDs,
   a correction can look like a removal and an addition.

## Later · Scheduled checks

Once recurring access is cleared, start with one run every 30 minutes.
Group matching subscriptions so one lookup serves everyone watching the
same scope. Skip overlapping runs and back off on throttling. Measure run
time, request volume and schedule freshness before trying 15 minutes.

Keep the current capture in memory. Between runs, retain the latest confirmed
screening keys and observation time per scope, plus pending and delivered
event IDs. A local SQLite transaction saves the new baseline and pending
events together. Retry pending deliveries with the same event ID. A future
Cloud Run Job would need durable state outside the container.

## User watches and delivery

Cloud Scheduler can trigger one Cloud Run Job. Firestore can hold one document
per watch, one per monitored movie/cinema/day, and one per pending delivery.
Keep user contact details separate from events.

- `user_id` identifies a person. One person can have many watches.
- `subscription_id` identifies one watch. Generate it once on the server so
  a user can edit or cancel a watch without changing their other preferences.
- `event_id` identifies a screening addition across retries.
- Use `user_id + event_id` for one notification per person even when watches
  overlap. Retain matching watch IDs for diagnostics.

A Pub/Sub subscription belongs to a downstream consumer. If delivery moves
to a separate worker, one consumer subscription can serve all users. Check
delivery IDs on retries and use the same idempotency key with a sender that
supports it. Pub/Sub message IDs alone cannot deduplicate a republished event.

## Frontend demo and remaining work

The movie-first preview supports date, cinema, language and format preferences.
The local server saves email subscriptions in SQLite. A private link lets a
subscriber manage one watch without creating an account. Only the standalone
preview simulates watches in the current tab.
A saved schedule shows its last confirmation time. Missing coverage and
confirmed empty results have separate messages.

The local notify command matches verified alerts to stored additions. It
previews counts by default and sends through Gmail on explicit request.
Next, schedule collection and delivery locally with retry limits. The
collector still checks a single cinema and day per run. The feed retains
confirmed state, so a later failed attempt needs separate tracking before
the UI can flag a stale observation. Premium preferences need live validation.

## Extraction backlog

- Verify 3D, XD, DBOX, PREMIER, INFINITY VISION and combined formats against
  individual cards. Preserve separate screenings at the same time.
- Verify the seat labels Alta, Media, Baja and Lleno on individual screenings.
  Keep availability unknown when only the legend is visible. Consider a
  separate alert when seats become available again.
- Track ticket sales opening only with explicit sale evidence. Keep this
  separate from publication and seat counts.
- Test two consecutive captures of the same scope, a confirmed empty day,
  and a date that appears later. A missing date tab remains unknown.

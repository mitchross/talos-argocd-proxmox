# Incident: gateway 502s on the orders API

At about 10:17 the API gateway started returning 502 for most `/api/orders/*` requests. `incident.log` (below)
holds the merged logs of four services (gateway, orders, inventory, payments) from 10:00 to 10:18, one event per
line: time, event id, service, level, message. The orders service talks to Postgres through a connection pool.

Find the root cause. Pick exactly one letter:

- **A** payment provider latency backs requests up through the gateway
- **B** slow inventory queries hold orders' requests (and their connections) open
- **C** the orders pool was made too small for normal load
- **D** the gateway's upstream timeout is misconfigured
- **E** the database server itself is overloaded
- **F** orders leaks a pool connection on a failing request path

Then give the event id of the **first log line where the root cause happens**: the earliest event that is an
instance of the cause itself, not a symptom, not a config change and not a later repeat.

Answer as `<letter>:<event id>` in lowercase, for example `x:evt-0001`.

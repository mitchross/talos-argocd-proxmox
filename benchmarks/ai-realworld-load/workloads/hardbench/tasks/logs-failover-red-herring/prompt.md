# Incident: billing writes fail after a database failover

Billing (3 replicas) started returning 500 on every write at about 14:35 and kept failing until someone restarted
the pods by hand. Reads kept working. You get the rendered config of the billing service (`billing.yaml`) and the
merged logs of billing, Postgres (`pg-0`, `pg-1`, Patroni) and the PDF renderer (`incident.log`). Every log line
has a line id after the time.

Find the **one configuration key in `billing.yaml` whose value caused the write failures**. Write it as its full
dotted path, for example `http.read_timeout_ms`.

Then give the line id of the **first log line where billing acts on that bad value**: the earliest line that shows
the setting taking effect in this incident, not the first error it leads to and not an unrelated earlier problem.

Answer as `<dotted key>:<line id>` in lowercase, for example `cache.url:ln-0001`.

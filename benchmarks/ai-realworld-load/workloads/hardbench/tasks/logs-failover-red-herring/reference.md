Patroni promotes pg-1 and demotes pg-0 to a read-only standby at 14:35:02. Billing lists both hosts but with `target_session_attrs: any`, so on reconnect libpq takes the first host that answers, pg-0, which is now a standby. Writes then fail with "read-only transaction" while reads work. The first pod to reconnect to pg-0 after the demotion is billing-6d9f-def34 at 14:35:04.8. The retry_backof typo and the Redis error are real but harmless and earlier.

ANSWER: database.target_session_attrs:ln-3192

In-use connections step up by one after every failed `/orders/export` (status 500, csv encode error) and never come back down, even when traffic is quiet. Successful exports and the earlier 400 export change nothing, inventory recovered at 10:08, and the pool max of 20 is far above the normal load of 2 to 4. The pool fills up, requests wait 5 s, and the gateway times out with 502.

ANSWER: f:evt-1119

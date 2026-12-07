`allow-all-ingress-temp` opens every pod in shop to 0.0.0.0/0, and Hubble shows world traffic reaching web and even postgres. This temporary policy that nobody removed is the broken object.

ANSWER: networkpolicy/allow-all-ingress-temp:spec.ingress[0].from[0].ipBlock.cidr

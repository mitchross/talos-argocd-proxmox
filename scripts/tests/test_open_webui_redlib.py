"""Open WebUI may fetch Redlib's gateway address and no other private address."""
import asyncio
import importlib.util
import ipaddress
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]
OWU = ROOT / 'my-apps/ai/open-webui'
GATEWAY = ROOT / 'infrastructure/networking/gateway/gateway-internal-dmz.yaml'


def env():
    lines = (OWU / 'open-webui-configmap.env').read_text().splitlines()
    return dict(line.split('=', 1) for line in lines if line and not line.startswith('#'))


def load_filter():
    spec = importlib.util.spec_from_file_location('reddit_filter', OWU / 'functions/reddit-links-filter.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class OpenWebUIRedlibTests(unittest.TestCase):
    def test_only_the_redlib_gateway_is_reachable(self):
        self.assertEqual(env()['ENABLE_LOCAL_WEB_FETCH'], 'True')
        entries = env()['WEB_FETCH_FILTER_LIST'].split(',')
        self.assertTrue(all(entry.startswith('!') for entry in entries))
        nets = [ipaddress.ip_network(entry[1:]) for entry in entries]
        gateway = ipaddress.ip_address(re.search(r'value: (192\.168\.\d+\.\d+)', GATEWAY.read_text()).group(1))

        lan = ipaddress.ip_network('192.168.0.0/16')
        blocked = ipaddress.collapse_addresses(net for net in nets if net.version == 4 and net.subnet_of(lan))
        self.assertEqual(set(blocked), set(lan.address_exclude(ipaddress.ip_network(gateway))))
        self.assertFalse(any(gateway in net for net in nets))
        for address in ['10.96.0.1', '172.16.0.1', '127.0.0.1', '169.254.169.254', '100.64.0.1', '::1', 'fd00::1', 'fe80::1']:
            self.assertTrue(any(ipaddress.ip_address(address) in net for net in nets), address)
        self.assertFalse(any(ipaddress.ip_address('1.1.1.1') in net for net in nets))

    def test_hint_joins_an_existing_system_prompt(self):
        mod = load_filter()
        run = lambda messages: asyncio.run(mod.Filter().inlet({'messages': messages}))['messages']
        user = {'role': 'user', 'content': 'hi'}
        self.assertEqual(run([user]), [{'role': 'system', 'content': mod.HINT}, user])
        out = run([{'role': 'system', 'content': 'Be brief.'}, user])
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]['content'], 'Be brief.\n\n' + mod.HINT)


if __name__ == '__main__':
    unittest.main()

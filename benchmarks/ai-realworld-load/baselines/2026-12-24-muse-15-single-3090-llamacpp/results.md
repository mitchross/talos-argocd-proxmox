# LLM comparison 20261224T232819Z

Gateway `https://vllm.vanillax.me/v1` · thinking `low` · repeats 3 · started 2026-12-24 23:28:19Z

Client-side timings straight to llama-server via https://vllm.vanillax.me/v1 (no LiteLLM hop); medians over repeats. prefill tok/s = prompt tokens / TTFT.

| Prompt | Model | TTFT s | Prefill tok/s | Decode tok/s | Total s | Prompt tok | Output tok | Finish | Errors |
|---|---|---:|---:|---:|---:|---:|---:|---|---:|
| short-chat | qwen4-35b-a3b | 0.43 | 473.4 | 18.64 | 14.09 | 205 | 256 | length,stop | 0 |
| prefill-8k | qwen4-35b-a3b | 6.96 | 839.8 | 19.32 | 10.12 | 5841 | 60 | stop ✓needle | 0 |
| coding | qwen4-35b-a3b | 0.53 | 525.7 | 18.15 | 69.73 | 276 | 1270 | stop | 0 |
| reverse-engineering | qwen4-35b-a3b | 0.63 | 559.1 | 14.04 | 73.64 | 350 | 1025 | stop | 0 |

## Outputs (first repeat)

### Short chat (`short-chat`)

<table><tr><th>qwen4-35b-a3b</th></tr><tr>
<td valign="top"><pre>A Kubernetes Deployment manages a set of interchangeable, stateless pods that can be created, deleted, and rescheduled in any order behind a stable ClusterIP service. A StatefulSet manages state</pre></td>
</tr></table>

### 8K-context prefill (needle recall) (`prefill-8k`)

<table><tr><th>qwen4-35b-a3b</th></tr><tr>
<td valign="top"><pre>JADE-4471</pre></td>
</tr></table>

### Coding task (`coding`)

<table><tr><th>qwen4-35b-a3b</th></tr><tr>
<td valign="top"><pre>```python
import re
import unittest


_BINARY_SUFFIXES = {
    &quot;Ki&quot;: 1024,
    &quot;Mi&quot;: 1024 ** 2,
    &quot;Gi&quot;: 1024 ** 3,
    &quot;Ti&quot;: 1024 ** 4,
    &quot;Pi&quot;: 1024 ** 5,
    &quot;Ei&quot;: 1024 ** 6,
}

_DECIMAL_SUFFIXES = {
    &quot;n&quot;: 1e-9,
    &quot;u&quot;: 1e-6,
    &quot;m&quot;: 1e-3,
    &quot;k&quot;: 1e3,
    &quot;M&quot;: 1e6,
    &quot;G&quot;: 1e9,
    &quot;T&quot;: 1e12,
    &quot;P&quot;: 1e15,
    &quot;E&quot;: 1e18,
}

_PLAIN_RE = re.compile(r&quot;^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$&quot;)
_NUMBER_RE = re.compile(r&quot;^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$&quot;)


def parse_quantity(s: str) -&gt; float:
    if not isinstance(s, str):
        raise ValueError(&quot;quantity must be a string&quot;)
    t = s.strip()
    if not t:
        raise ValueError(&quot;empty quantity&quot;)

    # Binary suffixes (2 characters), e.g. 128Ki, 1.5Mi
    if len(t) &gt;= 3 and t[-2:] in _BINARY_SUFFIXES and _PLAIN_RE.match(t[:-2]):
        return float(t[:-2]) * _BINARY_SUFFIXES[t[-2:]]

    # Decimal suffixes (1 character), e.g. 500m, 1G, 100n
    if len(t) &gt;= 2 and t[-1] in _DECIMAL_SUFFIXES and _PLAIN_RE.match(t[:-1]):
        return float(t[:-1]) * _DECIMAL_SUFFIXES[t[-1]]

    # Plain integers/decimals and exponent forms, e.g. 42, 1.5, 2e3
    if _NUMBER_RE.match(t):
        return float(t)

    raise ValueError(f&quot;invalid quantity: {s!r}&quot;)


class TestParseQuantity(unittest.TestCase):
    def test_binary_suffixes(self):
        self.assertEqual(parse_quantity(&quot;1Ki&quot;), 1024.0)
        self.assertEqual(parse_quantity(&quot;1Mi&quot;), 1024 ** 2)
        self.assertEqual(parse_quantity(&quot;1Gi&quot;), 1024 ** 3)
        self.assertEqual(parse_quantity(&quot;1Ti&quot;), 1024 ** 4)
        self.assertEqual(parse_quantity(&quot;1Pi&quot;), 1024 ** 5)
        self.assertEqual(parse_quantity(&quot;1Ei&quot;), 1024 ** 6)
        self.assertEqual(parse_quantity(&quot;1.5Ki&quot;), 1536.0)

    def test_decimal_suffixes(self):
        self.assertAlmostEqual(parse_quantity(&quot;1n&quot;), 1e-9)
        self.assertAlmostEqual(parse_quantity(&quot;1u&quot;), 1e-6)
        self.assertAlmostEqual(parse_quantity(&quot;500m&quot;), 0.5)
        self.assertEqual(parse_quantity(&quot;1k&quot;), 1000.0)
        self.assertEqual(parse_quantity(&quot;1M&quot;), 1e6)
        self.assertEqual(parse_quantity(&quot;1G&quot;), 1e9)
        self.assertEqual(parse_quantity(&quot;1T&quot;), 1e12)
        self.assertEqual(parse_quantity(&quot;1P&quot;), 1e15)
        self.assertEqual(parse_quantity(&quot;1E&quot;), 1e18)

    def test_plain_and_exponent(self):
        self.assertEqual(parse_quantity(&quot;42&quot;), 42.0)
        self.assertEqual(parse_quantity(&quot;1.5&quot;), 1.5)
        self.assertEqual(parse_quantity(&quot;2e3&quot;), 2000.0)
        self.assertEqual(parse_quantity(&quot;1.5e-2&quot;), 0.015)

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            parse_quantity(&quot;10x&quot;)
        with self.assertRaises(ValueError):
            parse_quantity(&quot;&quot;)


if __name__ == &quot;__main__&quot;:
    unittest.main()
```</pre></td>
</tr></table>

### Reverse-engineering explanation (`reverse-engineering`)

<table><tr><th>qwen4-35b-a3b</th></tr><tr>
<td valign="top"><pre>### 1. Prototype

System V AMD64: `rdi`, `rsi`, `rdx` are the first three arguments.

```c
#include &lt;stddef.h&gt;
#include &lt;stdint.h&gt;

void decode(uint8_t *buf, size_t len, const uint8_t key[8]);
```

* `rdi / buf` — mutable buffer, transformed **in place**.
* `rsi / len` — number of bytes in `buf` to transform.
* `rdx / key` — pointer to an 8-byte table, read-only.

If `len == 0`, the function returns immediately without touching memory.

### 2. Equivalent C

```c
static uint8_t rol8(uint8_t v, unsigned n)
{
    return (uint8_t)((v &lt;&lt; n) | (v &gt;&gt; (8 - n)));
}

void decode(uint8_t *buf, size_t len, const uint8_t key[8])
{
    for (size_t i = 0; i &lt; len; ++i)
        buf[i] = rol8((uint8_t)(buf[i] ^ key[i &amp; 7]), 3);
}
```

Assembly details:

* `movzx ecx, byte ptr [rdi+rax]` — load byte `i`.
* `mov r8d, eax; and r8d, 7` — compute `i &amp; 7`, i.e. `i % 8`.
* `xor cl, byte ptr [rdx+r8]` — XOR with `key[i % 8]`.
* `rol cl, 3` — rotate the low byte left by 3 bits modulo 256.
* Store result back to `buf[i]`.

So each byte is independently transformed as:

```text
out[i] = rol8(in[i] ^ key[i mod 8], 3)
```

### 3. What the 8-byte table at `rdx` is for

It is a **repeating 8-byte XOR key**. Byte `i` is masked with the corresponding key byte before rotation, cycling every 8 positions:

```text
key index: 0 1 2 3 4 5 6 7 0 1 2 3 ...
```

The rotation itself is position-independent; all per-position variation comes from this table. It is a simple obfuscation / encoding scheme, not encryption in any strong sense.

### 4. Inverse transformation

To undo it, reverse the operations in reverse order: rotate **right** by 3 first, then XOR with the same key byte:

```c
static uint8_t ror8(uint8_t v, unsigned n)
{
    return (uint8_t)((v &gt;&gt; n) | (v &lt;&lt; (8 - n)));
}

void undo_decode(uint8_t *buf, size_t len, const uint8_t key[8])
{
    for (size_t i = 0; i &lt; len; ++i)
        buf[i] = (uint8_t)(ror8(buf[i], 3) ^ key[i &amp; 7]);
}
```

Check:

```text
y = rol8(x ^ k, 3)
ror8(y, 3) = x ^ k
ror8(y, 3) ^ k = x
```

`undo_decode` restores the original buffer exactly.</pre></td>
</tr></table>


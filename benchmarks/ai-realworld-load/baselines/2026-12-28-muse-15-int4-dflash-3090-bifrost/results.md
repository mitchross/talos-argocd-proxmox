# LLM comparison 20261228T054737Z

Gateway `https://bifrost.vanillax.me/v1` · thinking `low` · repeats 3 · started 2026-12-28 05:47:37Z

Client-side timings through LiteLLM; medians over repeats. prefill tok/s = prompt tokens / TTFT.

| Prompt | Model | TTFT s | Prefill tok/s | Decode tok/s | Total s | Prompt tok | Output tok | Finish | Errors |
|---|---|---:|---:|---:|---:|---:|---:|---|---:|
| short-chat | llamacpp-nvidia/muse-glimmer-1.5-30b-uncensored | 0.26 | 838.5 | 68.75 | 3.61 | 218 | 232 | length,stop | 0 |
| prefill-8k | llamacpp-nvidia/muse-glimmer-1.5-30b-uncensored | 6.38 | 917.8 | 98.8 | 7.04 | 5854 | 57 | stop ✓needle | 0 |
| coding | llamacpp-nvidia/muse-glimmer-1.5-30b-uncensored | 0.42 | 681.6 | 102.34 | 11.98 | 289 | 1222 | stop | 0 |
| reverse-engineering | llamacpp-nvidia/muse-glimmer-1.5-30b-uncensored | 0.41 | 874.7 | 83.56 | 12.68 | 363 | 1088 | stop | 0 |

## Outputs (first repeat)

### Short chat (`short-chat`)

<table><tr><th>llamacpp-nvidia/muse-glimmer-1.5-30b-uncensored</th></tr><tr>
<td valign="top"><pre>A Kubernetes Deployment manages a set of identical, interchangeable stateless replicas with rolling updates and no stable identity or persistent storage between restarts. A StatefulSet gives each pod a stable hostname, stable ordinal, ordered deployment/scaling, and optionally dedicated persistent volumes via volumeClaimTemplates, so pods retain their identity across rescheduling. Pick a Deployment for web servers and stateless microservices that scale horizontally behind a Service, and pick a StatefulSet for stateful workloads like databases, message brokers, or distributed caches (e.g., MySQL, Cassandra, ZooKeeper) that need persistent identity and storage.</pre></td>
</tr></table>

### 8K-context prefill (needle recall) (`prefill-8k`)

<table><tr><th>llamacpp-nvidia/muse-glimmer-1.5-30b-uncensored</th></tr><tr>
<td valign="top"><pre>JADE-4471</pre></td>
</tr></table>

### Coding task (`coding`)

<table><tr><th>llamacpp-nvidia/muse-glimmer-1.5-30b-uncensored</th></tr><tr>
<td valign="top"><pre>```python
import re
import unittest

_BINARY = {&quot;Ki&quot;: 1024**1, &quot;Mi&quot;: 1024**2, &quot;Gi&quot;: 1024**3, &quot;Ti&quot;: 1024**4,
           &quot;Pi&quot;: 1024**5, &quot;Ei&quot;: 1024**6}
_DECIMAL = {&quot;n&quot;: 1e-9, &quot;u&quot;: 1e-6, &quot;m&quot;: 1e-3, &quot;k&quot;: 1e3, &quot;M&quot;: 1e6,
            &quot;G&quot;: 1e9, &quot;T&quot;: 1e12, &quot;P&quot;: 1e15, &quot;E&quot;: 1e18}
_PATTERN = re.compile(
    r&quot;^(?P&lt;num&gt;\d+(?:\.\d*)?|\.\d+)&quot;
    r&quot;(?:(?P&lt;exp&gt;[eE][+-]?\d+)|(?P&lt;suffix&gt;Ki|Mi|Gi|Ti|Pi|Ei|n|u|m|k|M|G|T|P|E))?$&quot;
)

def parse_quantity(s: str) -&gt; float:
    if not isinstance(s, str):
        raise ValueError(&quot;quantity must be a string&quot;)
    m = _PATTERN.fullmatch(s.strip())
    if not m:
        raise ValueError(f&quot;invalid quantity: {s!r}&quot;)
    try:
        if m.group(&quot;exp&quot;):
            return float(m.group(&quot;num&quot;) + m.group(&quot;exp&quot;))
        suffix = m.group(&quot;suffix&quot;)
        if suffix in _BINARY:
            return float(m.group(&quot;num&quot;)) * _BINARY[suffix]
        if suffix in _DECIMAL:
            return float(m.group(&quot;num&quot;)) * _DECIMAL[suffix]
        return float(m.group(&quot;num&quot;))
    except ValueError as e:
        raise ValueError(f&quot;invalid quantity: {s!r}&quot;) from e

class TestParseQuantity(unittest.TestCase):
    def test_binary(self):
        self.assertEqual(parse_quantity(&quot;1Ki&quot;), 1024.0)
        self.assertEqual(parse_quantity(&quot;2Mi&quot;), 2 * 1024**2)
        self.assertEqual(parse_quantity(&quot;3Gi&quot;), 3 * 1024**3)
        self.assertEqual(parse_quantity(&quot;1Ti&quot;), 1024**4)
        self.assertEqual(parse_quantity(&quot;1Pi&quot;), 1024**5)
        self.assertEqual(parse_quantity(&quot;1Ei&quot;), 1024**6)

    def test_decimal(self):
        self.assertAlmostEqual(parse_quantity(&quot;1n&quot;), 1e-9)
        self.assertAlmostEqual(parse_quantity(&quot;1u&quot;), 1e-6)
        self.assertAlmostEqual(parse_quantity(&quot;500m&quot;), 0.5)
        self.assertEqual(parse_quantity(&quot;2k&quot;), 2000.0)
        self.assertEqual(parse_quantity(&quot;2M&quot;), 2e6)
        self.assertEqual(parse_quantity(&quot;2G&quot;), 2e9)
        self.assertEqual(parse_quantity(&quot;2T&quot;), 2e12)
        self.assertEqual(parse_quantity(&quot;2P&quot;), 2e15)
        self.assertEqual(parse_quantity(&quot;2E&quot;), 2e18)

    def test_plain_and_exponent(self):
        self.assertEqual(parse_quantity(&quot;42&quot;), 42.0)
        self.assertEqual(parse_quantity(&quot;1.5&quot;), 1.5)
        self.assertEqual(parse_quantity(&quot;2e3&quot;), 2000.0)
        self.assertEqual(parse_quantity(&quot;129e6&quot;), 129_000_000.0)

    def test_invalid(self):
        with self.assertRaises(ValueError):
            parse_quantity(&quot;1X&quot;)
        with self.assertRaises(ValueError):
            parse_quantity(&quot;&quot;)

if __name__ == &quot;__main__&quot;:
    unittest.main()
```</pre></td>
</tr></table>

### Reverse-engineering explanation (`reverse-engineering`)

<table><tr><th>llamacpp-nvidia/muse-glimmer-1.5-30b-uncensored</th></tr><tr>
<td valign="top"><pre>This is an **in-place byte-wise obfuscation / de-obfuscation** routine. It is its own type of stream cipher with a repeating 8-byte key and a fixed rotation.

### 1. C Prototype - System V AMD64 ABI

```c
void decode(unsigned char *buf,   // rdi: pointer to buffer, modified in place
            size_t       len,    // rsi: number of bytes to process
            const unsigned char key[8]); // rdx: 8-byte repeating XOR key table
```

* `rdi` = destination / source, same pointer.
* `rsi` = length. If `0`, returns immediately.
* `rdx` = pointer to an 8-byte key. It is only read, never written.

### 2. Equivalent C Code

```c
#include &lt;stddef.h&gt;
#include &lt;stdint.h&gt;

void decode(unsigned char *buf, size_t len, const unsigned char key[8])
{
    for (size_t i = 0; i &lt; len; i++) {
        uint8_t b = buf[i];

        // 1. XOR with repeating 8-byte key
        b ^= key[i &amp; 7];   // i % 8, r8d = eax &amp; 7

        // 2. Rotate Left by 3 bits (8-bit rotate)
        b = (uint8_t)((b &lt;&lt; 3) | (b &gt;&gt; 5)); // rol cl, 3

        buf[i] = b;
    }
}
```

The assembly does exactly this:

```asm
test    rsi, rsi       ; len == 0 ?
je      .done          ; yes -&gt; ret
xor     eax, eax       ; i = 0
.loop:
    movzx   ecx, byte ptr [rdi+rax]  ; ecx = buf[i]
    mov     r8d, eax
    and     r8d, 7                   ; r8 = i &amp; 7
    xor     cl, byte ptr [rdx+r8]    ; cl ^= key[r8]
    rol     cl, 3                    ; rol(cl, 3)
    mov     byte ptr [rdi+rax], cl   ; buf[i] = cl
    inc     rax                      ; i++
    cmp     rax, rsi
    jne     .loop
.done:
    ret
```

### 3. What the 8-byte table at `rdx` is for

It is a **repeating XOR key / mask**, indexed cyclically:

```
byte 0 -&gt; key[0]
byte 1 -&gt; key[1]
...
byte 7 -&gt; key[7]
byte 8 -&gt; key[0]
byte 9 -&gt; key[1]
...
```

`i &amp; 7` is `i % 8` for a power-of-two length. This is the only secret / configuration data. Without it the transformation is not reversible in a meaningful sense, and with a known plaintext/ciphertext pair of &gt;= 8 bytes the whole key can be recovered.

The `rol 3` makes it not just a plain XOR: order matters. XOR then rotate is equivalent to rotate then XOR with rotated key, but the implementation as written is XOR first, then rotate.

### 4. Function that undoes the transformation

Undo in reverse order: **rotate right by 3, then XOR** with the same key:

```c
void decode_inverse(unsigned char *buf, size_t len, const unsigned char key[8])
{
    for (size_t i = 0; i &lt; len; i++) {
        uint8_t b = buf[i];

        // 1. Rotate Right by 3 bits - inverse of rol 3
        b = (uint8_t)((b &gt;&gt; 3) | (b &lt;&lt; 5)); // ror cl, 3

        // 2. XOR again - XOR is its own inverse
        b ^= key[i &amp; 7];

        buf[i] = b;
    }
}
```

Equivalent assembly would be identical except `rol cl, 3` becomes `ror cl, 3`.

Note: Because XOR is self-inverse and rotation is invertible, applying `decode` then `decode_inverse` (or vice versa) with the same `key` restores the original buffer exactly.</pre></td>
</tr></table>


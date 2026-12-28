# LLM comparison 20261228T054925Z

Gateway `https://bifrost.vanillax.me/v1` · thinking `off` · repeats 3 · started 2026-12-28 05:49:25Z

Client-side timings through LiteLLM; medians over repeats. prefill tok/s = prompt tokens / TTFT.

| Prompt | Model | TTFT s | Prefill tok/s | Decode tok/s | Total s | Prompt tok | Output tok | Finish | Errors |
|---|---|---:|---:|---:|---:|---:|---:|---|---:|
| short-chat | llamacpp-amd/nemotron-cascade-3-30b-a3b | 0.88 | 104.7 | 24.18 | 6.7 | 92 | 119 | stop | 0 |
| prefill-8k | llamacpp-amd/nemotron-cascade-3-30b-a3b | 8.75 | 730.5 | 29.08 | 9.05 | 6390 | 8 | stop ✓needle | 0 |
| coding | llamacpp-amd/nemotron-cascade-3-30b-a3b | 0.93 | 175.8 | 23.26 | 45.56 | 163 | 1070 | stop | 0 |
| reverse-engineering | llamacpp-amd/nemotron-cascade-3-30b-a3b | 0.95 | 257.9 | 22.47 | 37.05 | 244 | 810 | stop | 0 |

## Outputs (first repeat)

### Short chat (`short-chat`)

<table><tr><th>llamacpp-amd/nemotron-cascade-3-30b-a3b</th></tr><tr>
<td valign="top"><pre>A **Deployment** is designed for stateless applications, such as web servers or APIs, where pods are meant to be identical and can be freely created, destroyed, or scaled up and down without losing any data; in contrast, a **StatefulSet** is used for stateful applications that require stable network identities and persistent local storage, such as databases, because it guarantees a unique, predictable pod hostname and ensures that pods are launched and terminated in a deterministic order to maintain the required data ordering.</pre></td>
</tr></table>

### 8K-context prefill (needle recall) (`prefill-8k`)

<table><tr><th>llamacpp-amd/nemotron-cascade-3-30b-a3b</th></tr><tr>
<td valign="top"><pre>JADE-4471</pre></td>
</tr></table>

### Coding task (`coding`)

<table><tr><th>llamacpp-amd/nemotron-cascade-3-30b-a3b</th></tr><tr>
<td valign="top"><pre>```python
import unittest
import re

def parse_quantity(s: str) -&gt; float:
    &quot;&quot;&quot;
    Converts a Kubernetes resource quantity string to a float.
    
    Supports:
    - Decimal suffixes: n, u, m, k, M, G, T, P, E
    - Binary suffixes: Ki, Mi, Gi, Ti, Pi, Ei
    - Plain integers and decimals
    - Exponent forms (e.g., 2e3)
    &quot;&quot;&quot;
    if not isinstance(s, str):
        raise ValueError(f&quot;Invalid quantity format: {s}&quot;)
    
    s = s.strip()
    if not s:
        raise ValueError(&quot;Quantity string cannot be empty&quot;)

    # Regex breakdown:
    # ^\s* : leading whitespace
    # (\d+\.?\d*|\.\d+) : numeric part (integer, decimal, or starting with dot)
    # ([eE][+-]?\d+)?     : optional exponent
    # \s*$ : trailing whitespace
    # ([kMGTPE]|Ki|Mi|Gi|Ti|Pi|Ei)? : optional suffix
    pattern = r&#x27;^(\s*)((?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)([kMGTPE]|Ki|Mi|Gi|Ti|Pi|Ei)?\s*$&#x27;
    match = re.match(pattern, s)
    
    if not match:
        raise ValueError(f&quot;Invalid quantity format: {s}&quot;)

    num_str, suffix = match.group(2), match.group(3)

    try:
        val = float(num_str)
    except ValueError:
        raise ValueError(f&quot;Invalid numeric value in quantity: {s}&quot;)

    # Multipliers based on Kubernetes specification
    decimal_multipliers = {
        &#x27;n&#x27;: 1e-9,
        &#x27;u&#x27;: 1e-6,
        &#x27;m&#x27;: 1e-3,
        &#x27;k&#x27;: 1e3,
        &#x27;M&#x27;: 1e6,
        &#x27;G&#x27;: 1e9,
        &#x27;T&#x27;: 1e12,
        &#x27;P&#x27;: 1e15,
        &#x27;E&#x27;: 1e18
    }
    
    binary_multipliers = {
        &#x27;Ki&#x27;: 1024,
        &#x27;Mi&#x27;: 1024**2,
        &#x27;Gi&#x27;: 1024**3,
        &#x27;Ti&#x27;: 1024**4,
        &#x27;Pi&#x27;: 1024**5,
        &#x27;Ei&#x27;: 1024**6
    }

    if suffix in decimal_multipliers:
        return val * decimal_multipliers[suffix]
    elif suffix in binary_multipliers:
        return val * binary_multipliers[suffix]
    
    return val

class TestParseQuantity(unittest.TestCase):
    def test_decimal_suffixes(self):
        self.assertAlmostEqual(parse_quantity(&quot;1k&quot;), 1000.0)
        self.assertAlmostEqual(parse_quantity(&quot;1M&quot;), 1e6)
        self.assertAlmostEqual(parse_quantity(&quot;1G&quot;), 1e9)
        self.assertAlmostEqual(parse_quantity(&quot;1T&quot;), 1e12)
        self.assertAlmostEqual(parse_quantity(&quot;1P&quot;), 1e15)
        self.assertAlmostEqual(parse_quantity(&quot;1E&quot;), 1e18)

    def test_binary_suffixes(self):
        self.assertAlmostEqual(parse_quantity(&quot;1Ki&quot;), 1024.0)
        self.assertAlmostEqual(parse_quantity(&quot;1Mi&quot;), 1024**2)
        self.assertAlmostEqual(parse_quantity(&quot;1Gi&quot;), 1024**3)
        self.assertAlmostEqual(parse_quantity(&quot;1Ti&quot;), 1024**4)
        self.assertAlmostEqual(parse_quantity(&quot;1Pi&quot;), 1024**5)
        self.assertAlmostEqual(parse_quantity(&quot;1Ei&quot;), 1024**6)

    def test_small_suffixes(self):
        self.assertAlmostEqual(parse_quantity(&quot;1m&quot;), 0.001)
        self.assertAlmostEqual(parse_quantity(&quot;1u&quot;), 1e-6)
        self.assertAlmostEqual(parse_quantity(&quot;1n&quot;), 1e-9)

    def test_plain_and_decimal(self):
        self.assertEqual(parse_quantity(&quot;100&quot;), 100.0)
        self.assertEqual(parse_quantity(&quot;1.5&quot;), 1.5)
        self.assertEqual(parse_quantity(&quot;.5&quot;), 0.5)

    def test_exponent_form(self):
        self.assertAlmostEqual(parse_quantity(&quot;2e3&quot;), 2000.0)
        self.assertAlmostEqual(parse_quantity(&quot;1.5e-2&quot;), 0.015)

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError): parse_quantity(&quot;&quot;)
        with self.assertRaises(ValueError): parse_quantity(&quot;abc&quot;)

if __name__ == &quot;__main__&quot;:
    unittest.main()
```</pre></td>
</tr></table>

### Reverse-engineering explanation (`reverse-engineering`)

<table><tr><th>llamacpp-amd/nemotron-cascade-3-30b-a3b</th></tr><tr>
<td valign="top"><pre>Based on the assembly provided, here is the detailed analysis.

### 1. C Prototype and Argument Roles
The function follows the x86-64 System V ABI. The arguments are mapped as follows:
*   **`rdi`**: First argument $\rightarrow$ `unsigned char *in_out`
*   **`rsi`**: Second argument $\rightarrow$ `size_t len`
*   **`rdx`**: Third argument $\rightarrow$ `const uint8_t *table` (an 8-byte lookup table)

**Prototype:**
```c
void transform_buffer(unsigned char *buffer, size_t length, const uint8_t *substitution_table);
```

---

### 2. Equivalent C Code
The assembly implements a byte-wise transformation where each byte is rotated and XORed with a value from the provided table.

```c
#include &lt;stdint.h&gt;
#include &lt;stddef.h&gt;

void transform_buffer(unsigned char *buffer, size_t length, const uint8_t *table) {
    if (length == 0) return;

    for (size_t i = 0; i &lt; length; i++) {
        // 1. Get the current byte and its index
        uint8_t val = buffer[i];
        size_t idx = i;

        // 2. Determine which table entry to use based on the index modulo 8
        uint8_t mask = (uint8_t)(idx &amp; 7);

        // 3. XOR with the table and rotate left by 3 bits
        val ^= table[mask];
        val = (val &lt;&lt; 3) | (val &gt;&gt; 5);

        // 4. Store the result back into the buffer
        buffer[i] = val;
    }
}
```

---

### 3. What is the 8-byte table at `rdx` for?
The table at `rdx` acts as a **positional substitution mask**. 

Instead of using a unique XOR key for every byte in the input, the function uses a repeating cycle of 8 bytes. The index of the current character in the buffer (`rax`) is masked with `7` (`and r8d, 7`), which effectively calculates `index % 8`. This ensures that:
1.  **Determinism**: The transformation for a byte at position $i$ depends only on the value of the byte and its position modulo 8.
2.  **Small Footprint**: Only 8 bytes are required regardless of whether the input string is 10 bytes or 10,000 bytes long.
3.  **Interleaving**: It effectively creates 8 separate &quot;streams&quot; of data that are all transformed using the same key but processed at different offsets.

---

### 4. Undo Function (Inverse Transformation)
To reverse this process, we must perform the inverse operations in the opposite order:
1.  **Rotate Right** by 3 bits.
2.  **XOR** with the same table entry (since $A \oplus B \oplus B = A$).
3.  **Iterate** through the buffer.

```c
#include &lt;stdint.h&gt;
#include &lt;stddef.h&gt;

void undo_transform_buffer(unsigned char *buffer, size_t length, const uint8_t *table) {
    if (length == 0) return;

    for (size_t i = 0; i &lt; length; i++) {
        uint8_t val = buffer[i];
        size_t idx = i;
        uint8_t mask = (uint8_t)(idx &amp; 7);

        // 1. Reverse the rotate left by 3 (Rotate right by 3)
        val = (val &gt;&gt; 3) | (val &lt;&lt; 5);

        // 2. Reverse the XOR
        val ^= table[mask];

        buffer[i] = val;
    }
}
```</pre></td>
</tr></table>


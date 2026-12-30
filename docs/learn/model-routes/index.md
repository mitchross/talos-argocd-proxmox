# Where does your AI run? { #routes }

Your PCs and Hermes use **three subscriptions**. Pi Roam runs in the cluster and sends local model requests through **Bifrost**.

<div class="model-routes">
  <!-- Material rewrites [href] on instant navigation. SVG use.href is read-only, so use xlink:href. -->
  <svg class="symbols" aria-hidden="true" xmlns="http://www.w3.org/2000/svg">
    <defs>
      <marker id="arrow" markerWidth="7" markerHeight="7" refX="6.4" refY="3.5" orient="auto">
        <path d="M0 0L7 3.5 0 7Z" fill="currentColor"/>
      </marker>
      <g id="computer">
        <rect x="-66" y="-38" width="98" height="66" rx="5" fill="var(--mint)"/>
        <path d="M-66 15H32M-28 28L-32 40H-3L-7 28M-42 40H6"/>
        <path d="M-51 -21l9 8-9 8m16 0h15" fill="none"/>
        <rect x="-8" y="-11" width="66" height="46" rx="4" fill="var(--gold)"/>
        <path d="M-16 34H66L61 41H-11Z"/><path d="M20 5h10m-10 9h16" stroke-width="2"/>
      </g>
      <g id="cloud">
        <path d="M-66 31a26 26 0 0 1-1-52A34 34 0 0 1-9-35A42 42 0 0 1 63-21A26 26 0 1 1 66 31Z" fill="var(--lilac)"/>
      </g>
      <g id="server">
        <rect x="-51" y="-37" width="102" height="33" rx="6" fill="var(--peach)"/>
        <rect x="-51" y="3" width="102" height="33" rx="6" fill="var(--peach)"/>
        <circle cx="-34" cy="-20" r="5"/><circle cx="-34" cy="20" r="5"/>
        <path d="M4 -25v10m10-10v10m10-10v10m10-10v10M4 15v10m10-10v10m10-10v10m10-10v10"/>
      </g>
      <g id="window">
        <rect x="-72" y="-38" width="144" height="76" rx="6" fill="var(--lilac)"/>
        <path d="M-72-18H72V32Q72 38 66 38H-66Q-72 38-72 32Z"/>
        <path d="M-60-28h1m8 0h1m8 0h1" stroke-width="4"/>
      </g>
      <g id="key">
        <path d="M-5 7a21 21 0 1 1 0-14h39l8 7-9 9-8-7-7 7-8-7-6 5Z" fill="var(--gold)"/>
        <circle cx="-29" cy="0" r="5"/>
      </g>
      <g id="chip">
        <rect x="-42" y="-42" width="84" height="84" rx="6" fill="var(--card,var(--gold))"/>
        <rect x="-28" y="-27" width="56" height="54" rx="3"/>
        <path d="M-28-51v9m14-9v9M0-51v9m14-9v9m14-9v9M-28 42v9m14-9v9M0 42v9m14-9v9m14-9v9M-51-28h9m-9 14h9M-51 0h9m-9 14h9m-9 14h9M42-28h9m-9 14h9M42 0h9m-9 14h9m-9 14h9"/>
      </g>
      <rect id="bifrost" x="-69" y="-26" width="138" height="52" rx="6" style="fill:var(--peach)"/>
    </defs>
  </svg>
  <div class="route-map">
    <svg class="wide" viewBox="0 0 958 422" role="img" aria-labelledby="map-title" aria-describedby="map-desc">
      <title id="map-title">How the PCs, Hermes and Pi Roam reach models</title>
      <desc id="map-desc">PCs and Hermes can use three subscriptions. CachyOS also runs Strata. Pi Roam and Hermes reach cluster GPUs via Bifrost. Codex in Roam needs its own sign-in.</desc>
      <path class="wire" data-link="web plans" d="M160 73H202"/>
      <path class="wire" data-link="hermes plans" d="M482 73H414"/>
      <g data-link="hermes gateway">
        <path class="wire" d="M545 149V206"/>
        <text class="sub start" x="560" y="184">Helpers</text>
      </g>
      <path class="wire" data-link="web roam" d="M89 176C89 242 172 242 225 242"/>
      <path class="wire" data-link="web pc" d="M89 176V268"/>
      <path class="wire" data-link="roam gateway" d="M391 242H466"/>
      <path class="wire optional" data-link="roam openai" d="M308 290V335"/>
      <path class="wire" data-link="gateway muse" d="M624 242C684 242 644 126 716 126"/>
      <path class="wire" data-link="gateway cascade" d="M624 242C684 242 644 348 716 348"/>
      <g data-pick="web" transform="translate(89 73)">
        <use xlink:href="#computer"/><text y="68">Your PCs</text><text class="sub" y="92">Mac + CachyOS</text>
      </g>
      <g data-pick="plans" transform="translate(308 73)">
        <use xlink:href="#cloud"/><text y="10">Subscriptions</text>
        <text class="sub" y="64">Codex · Claude Code</text><text class="sub" y="86">Antigravity</text>
      </g>
      <g data-pick="hermes" transform="translate(545 73)">
        <use xlink:href="#server"/><text y="65">Hermes</text>
      </g>
      <g data-pick="roam" transform="translate(308 242)">
        <use xlink:href="#window"/><text y="17">Pi Roam</text>
      </g>
      <g data-pick="gateway" transform="translate(545 242)">
        <use xlink:href="#bifrost"/><text y="7">Bifrost</text>
        <text class="sub" y="55">Cluster gateway</text>
      </g>
      <g data-pick="muse" transform="translate(778 126)">
        <use xlink:href="#chip"/><text y="6" style="font-size:16px">NV</text>
        <text class="start" x="68" y="-6">RTX 3090</text><text class="sub start" x="68" y="19">Muse</text>
      </g>
      <g data-pick="cascade" transform="translate(778 348)" style="--card:var(--mint)">
        <use xlink:href="#chip"/><text y="6" style="font-size:16px">AMD</text>
        <text class="start" x="68" y="-17">RX 6800</text>
        <text class="sub start" x="68" y="8">Nemotron</text><text class="sub start" x="68" y="30">Cascade-3</text>
      </g>
      <g data-pick="pc" transform="translate(89 319)">
        <use xlink:href="#chip" transform="scale(.78)"/><text y="5" style="font-size:14px">NV</text>
        <text y="67">Strata · RTX 3090</text><text class="sub" y="90">Muse Uncensored</text>
      </g>
      <g data-pick="openai" transform="translate(308 365)">
        <use xlink:href="#key"/><text class="start" x="61" y="-4">OpenAI Codex</text>
        <text class="sub start" x="61" y="21">Separate sign-in</text>
      </g>
    </svg>
    <svg class="compact" viewBox="0 0 360 560" role="img" aria-labelledby="phone-title" aria-describedby="phone-desc">
      <title id="phone-title">Model routes on desktop and in Kubernetes</title>
      <desc id="phone-desc">PCs and Hermes use subscriptions. Strata runs on CachyOS. Hermes and Pi Roam use Bifrost. Roam has a separate Codex login.</desc>
      <path class="wire" data-link="web plans" d="M65 148V70Q65 49 95 49"/>
      <path class="wire" data-link="hermes plans" d="M296 148V70Q296 49 264 49"/>
      <path class="wire" data-link="web pc" d="M64 234V285"/>
      <path class="wire" data-link="web roam" d="M64 234Q64 272 124 272"/>
      <path class="wire optional" data-link="roam openai" d="M182 307V346"/>
      <path class="wire" data-link="hermes gateway" d="M297 235V349"/>
      <path class="wire" data-link="roam gateway" d="M241 272Q274 272 274 310V349"/>
      <path class="wire" data-link="gateway muse" d="M290 400Q290 434 223 434H116Q79 434 79 457"/>
      <path class="wire" data-link="gateway cascade" d="M290 400V457"/>
      <g data-pick="plans" transform="translate(180 50)">
        <use xlink:href="#cloud" transform="scale(.81)"/><text y="8">Subscriptions</text>
        <text class="sub" y="49">Codex · Claude Code</text><text class="sub" y="68">Antigravity</text>
      </g>
      <g data-pick="web" transform="translate(65 178)">
        <use xlink:href="#computer" transform="scale(.59)"/><text y="46">Mac + CachyOS</text>
      </g>
      <g data-pick="hermes" transform="translate(296 178)">
        <use xlink:href="#server" transform="scale(.65)"/><text y="46">Hermes</text>
      </g>
      <g data-pick="pc" transform="translate(64 318)">
        <use xlink:href="#chip" transform="scale(.51)"/><text y="50">Strata</text>
        <text y="69" class="sub">PC RTX 3090</text><text y="87" class="sub">Muse Uncensored</text>
      </g>
      <g data-pick="roam" transform="translate(182 272)">
        <use xlink:href="#window" transform="scale(.72)"/><text y="13">Pi Roam</text>
      </g>
      <g data-pick="openai" transform="translate(182 365)">
        <use xlink:href="#key" transform="scale(.65)"/><text y="36">Codex</text><text class="sub" y="54">Sign in</text>
      </g>
      <g data-pick="gateway" transform="translate(290 375)">
        <use xlink:href="#bifrost" transform="scale(.74)"/><text y="6">Bifrost</text>
      </g>
      <g data-pick="muse" transform="translate(79 487)">
        <use xlink:href="#chip" transform="scale(.47)"/><text y="42">Cluster RTX 3090</text><text class="sub" y="60">Muse</text>
      </g>
      <g data-pick="cascade" transform="translate(290 487)" style="--card:var(--mint)">
        <use xlink:href="#chip" transform="scale(.47)"/><text y="42">RX 6800</text><text class="sub" x="-5" y="60">Nemotron Cascade-3</text>
      </g>
    </svg>
  </div>
  <div class="lab-controls" role="group" aria-label="Highlight a route" hidden>
    <button data-flow="overview" aria-pressed="true">All routes</button>
    <button data-flow="local" data-path="web plans" data-caption="Codex, Claude Code and Antigravity can run in your local checkout. Each uses its subscription directly." aria-pressed="false">PC apps</button>
    <button data-flow="hub" data-path="hermes plans gateway muse" data-caption="Hermes can run all three coding tools in its pod. For helper tasks such as context compression, it sends requests through Bifrost to cluster Muse." aria-pressed="false">Hermes</button>
    <button data-flow="muse" data-path="web roam gateway muse" data-caption="Pi Roam sends the request through Bifrost to Muse Glimmer 1.5 on the cluster RTX 3090. The GPU in your PC stays free." aria-pressed="false">Cluster Muse</button>
    <button data-flow="cascade" data-path="web roam gateway cascade" data-caption="Choose Nemotron Cascade-3 in Pi Roam to use the cluster RX 6800 through Bifrost. Use Medium thinking for tool calls." aria-pressed="false">Nemotron</button>
    <button data-flow="codex" data-path="web roam openai" data-caption="Codex in Roam needs a separate account sign-in. Roam sends the request to OpenAI. The agent still works inside the Roam pod." aria-pressed="false">Roam + Codex</button>
    <button data-flow="desktop" data-path="web pc" data-caption="Strata runs Muse Uncensored on the CachyOS RTX 3090. This local endpoint is private to the PC." aria-pressed="false">Strata</button>
  </div>
  <p id="caption" class="lab-result" aria-live="polite">Two RTX 3090s run Muse. Strata uses the card in the CachyOS PC. Bifrost routes requests to the card in the cluster.</p>
</div>

## Which files can the agent see? { #choose }

The agent works where you start it. Changing models keeps the same workspace.

### On your PC

Open Codex, Claude Code or Antigravity in the project to work on that checkout.
For local inference on CachyOS, load Muse Uncensored in Strata.

### In Kubernetes

Hermes runs coding tools in its pod. Pi Roam uses a separate pod with its own files.
A desktop shortcut opens the same Roam workspace as a browser tab.

<details markdown="1">
<summary>Why can’t Pi Roam reach Strata on my PC?</summary>

Inside the Roam pod, `127.0.0.1` points to the pod. Its network policy also blocks the desktop LAN.
Use a client running on the PC to reach Strata’s local address.

</details>

<details markdown="1">
<summary>How does Hermes choose a model?</summary>

Hermes starts with Claude Opus. Its fallback list puts Codex Astra first and Claude Sonnet second.
For coding, Hermes can launch Claude Code, Codex or Antigravity CLI. Context compression uses cluster Muse through Bifrost.

</details>

<details markdown="1">
<summary>How do I choose a model in Pi Roam?</summary>

Open the model picker. Choose Muse for the cluster RTX 3090 or Nemotron Cascade-3 for the RX 6800.
Use Medium thinking for Nemotron tool calls. The [Pi Roam guide](../../domains/ai-gpu/pi-roam.md) explains the picker and workspace limits.

For Codex, open **Settings → + New → Model provider → OpenAI Codex**.
Choose **Sign in**, approve with ChatGPT, then choose **Make**. Choose a model your account offers.

**Connect only a trusted workspace.** Roam agents can read saved logins. Codex sends the conversation to OpenAI.
The two Bifrost routes have no automatic cloud fallback.

</details>

## Check the routes { #sources }

Compare the [Roam picker](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/pi-roam/models.json)
with [Bifrost’s GPU routes](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/bifrost/config.json).
Check the [Hermes settings](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/hermes/config/config.yaml)
for the current chat model and fallback order.

[Desktop and pod tools](../../domains/ai-gpu/home-repo.md) · [Roam network policy](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/ai/pi-roam/network-policy.yaml) · [Roam sign-in instructions](https://github.com/earendil-works/pi/blob/v1.12.0/apps/roam/plugins/providers/README.md#for-people)

[Back to the diagram](#routes) · [Local AI guide](../../domains/ai-gpu/index.md)

<small>Visual reference · [An Illustrated Guide to AI Agents](https://github.com/HandsOnLLM/An-Illustrated-Guide-To-AI-Agents) · <time datetime="2026-12-29">29 Dec 2026</time></small>

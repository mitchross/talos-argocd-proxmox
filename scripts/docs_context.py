"""Publish the Git reading map and reuse the topic files as searchable captions."""

import json
import re
from html import escape
from pathlib import Path
from urllib.parse import urljoin

from mkdocs.structure.files import File

# Only match image paragraphs after Markdown has escaped code and rendered attributes.
IMAGE_BLOCK = re.compile(
    r'<div class="restore-lab">.*?</div>|<p>(?:\s*<img\b[^>]*>)+\s*</p>', re.DOTALL
)
IMAGE = re.compile(r'<img\b[^>]*\bsrc="[^"]*assets/figures/([\w-]+)\.svg"[^>]*>')


def on_files(files, *, config):
    docs = Path(config.docs_dir)
    reading_map = (docs.parent / "llms.txt").read_text(encoding="utf-8")
    topics = {}
    captions = {}
    for path in sorted((docs / "context").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if f"(docs/context/{path.name})" not in reading_map:
            raise ValueError(f"Add {path.name} to llms.txt")
        for source in [data["guide"], *data["sources"]]:
            if not (docs.parent / source).is_file():
                raise ValueError(f"{path.name} references missing file {source}")
        for name, caption in data["figures"].items():
            if name in captions or not caption.strip():
                raise ValueError(f"Missing or duplicate caption for {name}")
            captions[name] = caption
        topics[path.stem] = data

    drawings = {path.stem for path in (docs / "assets/figures").glob("*.svg")}
    if drawings != captions.keys():
        raise ValueError(f"Check the SVGs and context files for {sorted(drawings ^ captions.keys())}")
    config.extra["diagram_captions"] = captions
    config.extra["diagram_topics"] = topics

    raw = config.repo_url.replace("github.com/", "raw.githubusercontent.com/") + "/main/"

    def site_link(match):
        path = match[1]
        if not (docs.parent / path).is_file():
            raise ValueError(f"Missing llms.txt target {path}")
        if path.startswith("docs/context/"):
            return f"]({urljoin(config.site_url, path.removeprefix('docs/'))})"
        return f"]({raw}{path})"

    public_map = re.sub(r"\]\((?!https?://)([^)]+)\)", site_link, reading_map)
    files.append(File.generated(config, "llms.txt", content=public_map))
    bundle = {"repository": config.repo_url, "topics": topics}
    payload = json.dumps(bundle, ensure_ascii=False, indent=2) + "\n"
    files.append(File.generated(config, "diagrams.json", content=payload))


def on_page_markdown(markdown, *, page, config, files):
    if page.file.src_uri != "ai-context.md":
        return markdown
    markdown = markdown.replace(
        "[Reading map](../llms.txt)", "[Reading map](llms.txt) · [All topics as JSON](diagrams.json)"
    )
    blocks = []
    for key, topic in config.extra["diagram_topics"].items():
        body = json.dumps({"repository": config.repo_url, **topic}, ensure_ascii=False, indent=2)
        guide = topic["guide"].removeprefix("docs/")
        blocks.append(
            f'<details id="{key}" markdown="1">\n'
            f'<summary>{escape(topic["topic"])}</summary>\n\n'
            f'[Read the guide]({guide}) · [Open JSON](context/{key}.json)\n\n'
            f'```json\n{body}\n```\n\n</details>'
        )
    return markdown.replace("<!-- topics -->", "\n\n".join(blocks))


def on_page_content(html, *, page, config, files):
    paired = set()

    def pair(match):
        block = match[0]
        # The recovery simulator pairs one drawing with the selected table row.
        if block.startswith("<div") or "assets/figures/" not in block:
            return block
        images = list(IMAGE.finditer(block))
        if len(images) != 2 or block.count("<img ") != 2:
            raise ValueError(f"{page.file.src_uri} needs two drawings per figure paragraph")

        figures = []
        for image in images:
            alt = re.search(r'\balt="([^"]*)"', image[0])
            if not alt or not alt[1].strip():
                raise ValueError(f"{page.file.src_uri} needs alt text for {image[1]}")
            paired.add(image[1])
            caption = escape(config.extra["diagram_captions"][image[1]])
            figures.append(f"<figure><p>{image[0]}</p><figcaption>{caption}</figcaption></figure>")
        return '<div class="illustrations">' + "".join(figures) + "</div>"

    html = IMAGE_BLOCK.sub(pair, html)
    # Material removes the mermaid class while it loads the renderer. Keep a stable scroll container.
    html = re.sub(
        r'<pre class="mermaid">.*?</pre>', r'<div class="diagram-scroll">\g<0></div>', html, flags=re.DOTALL
    )
    for topic in config.extra["diagram_topics"].values():
        if topic["guide"] == f"docs/{page.file.src_uri}":
            missing = topic["figures"].keys() - paired
            if missing:
                raise ValueError(f"{page.file.src_uri} needs paired drawings for {sorted(missing)}")
    return html

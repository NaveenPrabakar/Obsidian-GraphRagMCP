from vault_graph.parser import chunk_id_for, normalize_key, parse_note

SAMPLE = """---
tags: [demo]
---
Intro with a link to [[Other Note]].

# Alpha
Alpha body, see [[Beta#Setup|the setup]] and ![[Diagram]].

## Alpha One
One body with `[[ignored]]` inline code.

### Alpha One A
Deep body.

## Alpha Two
```python
# not a heading
x = "[[also ignored]]"
```
Two body.

# Gamma
Gamma body.
"""


def parse():
    return parse_note(SAMPLE, "folder/My Note.md")


def test_key_and_title():
    note = parse()
    assert note.key == "my note"
    assert note.title == "My Note"
    assert note.chunks[0].id == "my note::0"


def test_hierarchy():
    note = parse()
    by_heading = {c.heading: c for c in note.chunks}
    assert by_heading["Alpha"].parent_id == "my note::0"
    assert by_heading["Alpha One"].parent_id == by_heading["Alpha"].id
    assert by_heading["Alpha One A"].parent_id == by_heading["Alpha One"].id
    assert by_heading["Alpha Two"].parent_id == by_heading["Alpha"].id
    assert by_heading["Gamma"].parent_id == "my note::0"
    assert by_heading["Alpha One A"].breadcrumb == "My Note > Alpha > Alpha One > Alpha One A"


def test_frontmatter_removed_and_preamble_kept():
    note = parse()
    assert "tags" not in note.chunks[0].text
    assert note.chunks[0].text.startswith("Intro with a link")


def test_code_fence_is_not_a_heading_and_links_in_code_ignored():
    note = parse()
    headings = [c.heading for c in note.chunks]
    assert "not a heading" not in headings
    two = next(c for c in note.chunks if c.heading == "Alpha Two")
    assert "# not a heading" in two.text
    assert two.links == []


def test_wikilinks_variants():
    note = parse()
    root_links = note.chunks[0].links
    assert [l.target_key for l in root_links] == ["other note"]
    alpha = next(c for c in note.chunks if c.heading == "Alpha")
    assert [(l.target_key, l.heading, l.alias) for l in alpha.links] == [
        ("beta", "Setup", "the setup"),
        ("diagram", None, None),
    ]
    one = next(c for c in note.chunks if c.heading == "Alpha One")
    assert one.links == []


def test_no_headings():
    note = parse_note("just text", "plain.md")
    assert len(note.chunks) == 1
    assert note.chunks[0].text == "just text"


def test_skipped_heading_levels():
    note = parse_note("# A\n### C\n## B\n", "x.md")
    by = {c.heading: c for c in note.chunks}
    assert by["C"].parent_id == by["A"].id
    assert by["B"].parent_id == by["A"].id


def test_helpers():
    assert normalize_key("Folder/Sub/Note.MD") == "note"
    assert chunk_id_for("Folder/My Note.md") == "my note::0"
    assert chunk_id_for("My Note::3") == "my note::3"


FRONTMATTER = """---
tags: [Project, "#Ideas", project]
aliases:
  - Graph Notes
  - GN
---
Body text.
"""


def test_frontmatter_tags_and_aliases():
    note = parse_note(FRONTMATTER, "Graphs.md")
    assert note.tags == ["ideas", "project"]
    assert note.aliases == ["Graph Notes", "GN"]
    assert note.alias_keys == ["gn", "graph notes"]
    assert note.chunks[0].text == "Body text."


def test_frontmatter_string_forms_and_bad_yaml():
    a = parse_note("---\ntags: one, two\nalias: Solo\n---\nx", "A.md")
    assert a.tags == ["one", "two"]
    assert a.aliases == ["Solo"]
    bad = parse_note("---\ntags: [unclosed\n---\nBody", "B.md")
    assert bad.tags == [] and bad.chunks[0].text == "Body"


def test_alias_equal_to_own_name_is_dropped():
    note = parse_note("---\naliases: [Graphs]\n---\nx", "Graphs.md")
    assert note.alias_keys == []

# Writing stories and other texts

## Thematic stories

A thematic story (a flood, an emigration, a house) goes in the lineage folder, `data/stories/<lineage-slug>/<topic>.md`, and needs no config. A file there whose name matches no branch and that no branch lists in `extra.stories` is a thematic story. The lineage page lists it, the stories index groups it under the lineage, and the home card links it under "Also:".

## Living people

The website shows living people only when `living_policy.show_on_web` in `project.json` is `true`. With any other value, or none, it hides their pages. It cannot filter what someone writes, so the names have to stay out of the text.

- This covers every hand-written text: stories, news, highlights, captions, lineage descriptions, record notes, titles, and the site's name and introduction in `project.json`.
- The last chapter of a lineage story gives relationships alone, such as "one daughter and two grandchildren". Where the site shows living people, it may give names and relationships, and nothing more.
- A person counts as living while no death is known and they could still be alive. When in doubt, leave the name out.
- To find the texts that already name someone, run `person privacy <id> restricted --dry-run`. It changes nothing and lists them under `mentions`.

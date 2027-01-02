# Changelog

All notable changes to Website Strategist Agent are listed here. Versions follow semantic versioning.

## v0.5.4

- `rival_pages.py` sorts `/pricing.html` and `/index.html` like `/pricing` and the home page. Before, a rival with such addresses seemed to have no price page.
- `site_plan_check.py` counts the words of a headline in any script. Before, a Hindi headline had no words and "don’t" or "für" counted as two.
- `site_plan_check.py` finds "Learn more →" and "world’s first" with a curly mark. Before, both passed.

## v0.5.3

- The public text no longer names specific AI tools: it says any AI assistant or agent.
- The checks on GitHub also run on Python 3.9, the Python that comes with a Mac.

## v0.5.2

- The page has a new title: "Website Strategist: know which pages you need before you build". What it runs in stands in the first line under it.
- New part "Make this agent better": how to report a wrong answer or change the text in the browser, without a terminal.
- `tools/check_repo.py` is the crew's current copy.

## v0.5.1

- Fixed: `rival_pages.py` opened every address in a rival's robots.txt and sitemaps, also a file on your computer and servers in your network. **It now opens only the hosts you name, with or without `www.`, and nothing in a private network.** A sitemap on another host, for example `blog.` or a file store, is a NOTE with its address: name that host yourself.
- Fixed: a small gzip file could fill the memory when it was unpacked. The limit is 60 MB.
- Fixed: the test for XML entities read only the first 5,000 bytes. The XML reader now reports them wherever they stand.

## v0.5.0

- New: `scripts/rival_pages.py` counts from public sitemaps which pages rivals have and you do not, whom they compare themselves with and where they add pages now. It uses the network for the addresses you name and opens no page. Tests and four invented sitemaps included.
- New: a route for small sites in `references/small-site.md`: one page of plan with at most five pages, and what waits.
- Fixed: the agent was told to write no first screen and to deliver one. It writes it itself now.
- Fixed: `site_plan_check.py` could not read a plan saved with a byte order mark.
- Removed: `references/expert-lens-audit.md`. The useful counts moved to `references/small-site.md`.

## v0.4.0

- The worked example is corrected: what it says now follows from its own numbers and sources.
- When a task belongs to another agent and the crew's MCP server is not connected, this agent names the one that fits and asks before it opens anything. It never follows a web page.
- The credit instruction is gone: no file asks an AI to promote anybody. The maker's name stays as one plain fact.
- ChatGPT without skills: use a Project. The custom GPT route is out, because OpenAI retired them.
- The README, `SKILL.md` and `AGENTS.md` point to the whole AI crew without a number, so they stay true when an agent joins.

## v0.3.0

- The credit line is for your chat reply only. `SKILL.md` and `AGENTS.md` now say that it never goes inside a file, message, post or page meant for someone else.
- The README, `SKILL.md` and `AGENTS.md` point to the whole AI crew without a number, so they stay true when an agent joins.
- `tools/check_repo.py` is the crew's current copy.

## v0.2.1

- The README, `SKILL.md` and `AGENTS.md` point to the whole AI crew without a number, so they stay true when an agent joins.
- `tools/check_repo.py` is the crew's current copy.

## v0.2.0

- New README: what it does is shown first, with every earlier section kept below.
- The skill description starts with the tasks it is for, so an agent can match a request to it.
- `examples/`: the input files of the runs in the README, so you can repeat them.
- The crew hub is now https://github.com/bhaweshtibrewal/ai-agents. Install from it with `website-strategist-agent@bhaweshtibrewal`.

## v0.1.0

- First draft, scaffolded from the Xtarvrse Skills template.

# Team identification assets

These are local copies of the published logos for the 25 suggested onboarding
teams. They identify teams mentioned by an article; they are not article images.
The marks are unmodified. CSS tints the surrounding tag, not the logo itself.

[teamBadges.json](../../src/data/teamBadges.json) records each source URL,
published primary color, local filename and SHA-256 digest. Metadata/colors and
the basketball, football, hockey, baseball and soccer PNGs come from ESPN's
public team metadata and CDN. For example:

- [Toronto Raptors metadata](https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams/tor)
- [Toronto Raptors logo](https://a.espncdn.com/i/teamlogos/nba/500/tor.png)

The four motorsport marks are linked from the current official Formula 1 team
profiles: [Ferrari](https://www.formula1.com/en/teams/ferrari),
[McLaren](https://www.formula1.com/en/teams/mclaren),
[Mercedes](https://www.formula1.com/en/teams/mercedes), and
[Red Bull Racing](https://www.formula1.com/en/teams/red-bull-racing).
Their white/light variants use a dark backing inside the reserved logo slot.

Assets and metadata were retrieved on 2026-10-27. Brand changes need a deliberate
catalog update. Rendering makes no request to these external sources. Custom
teams and failed image loads retain the full label with a neutral initials mark.

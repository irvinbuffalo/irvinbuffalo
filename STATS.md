# About the activity card

The profile card uses the same anonymous, publicly visible contribution calendar that GitHub serves for [irvinbuffalo](https://github.com/irvinbuffalo?tab=overview).

## What the numbers mean

- **Contributions in the last year:** GitHub's own calendar headline, checked against the sum of its daily counts. GitHub aligns the display to calendar weeks, so the displayed date window may contain slightly more than 365 days.
- **Active days:** dates with at least one contribution in that displayed window.
- **Longest active run:** the longest run of consecutive dates with at least one contribution within the displayed window. It is not an all-time streak.
- **Contribution calendar:** one cell for each date, arranged in weekly columns and using GitHub's activity-intensity levels. First and last columns may be partial.

GitHub contributions can include eligible commits, pull requests, reviews, issues, discussions, and repository activity. This is a record of activity rather than a count of features, manually written code, working hours, or production releases. GitHub documents its [contribution criteria](https://docs.github.com/en/account-and-profile/reference/profile-contributions-reference).

## Privacy and source

The generator fetches `https://github.com/users/irvinbuffalo/contributions` without a GitHub token or any other credentials. It reads only the calendar headline, dates, daily counts, and activity levels. It does not query private repositories, their names, source code, commit messages, or timestamps within a day.

GitHub can include anonymized private activity in this public calendar when the account owner chooses to share it. This card mirrors what GitHub makes public; it does not infer the public/private composition of the total. See [GitHub's contribution visibility documentation](https://docs.github.com/en/account-and-profile/how-tos/contribution-settings/manage-visibility-settings-for-private-contributions-and-achievements).

The public aggregate snapshot is in [data/public-activity.json](data/public-activity.json). The rendering code is in [scripts/update_activity.py](scripts/update_activity.py).

## Refresh and validation

[The workflow](.github/workflows/refresh-activity.yml) is configured to refresh once a week (Monday, 11:23 UTC), with a manual refresh option. Pushes do not trigger refreshes. GitHub schedules are best effort; the card's visible update date shows when its data was last retrieved successfully.

Before replacing any output, the generator checks the headline, every dated tooltip, the calendar range, and the sum of all daily counts, then validates both generated SVG documents. If the fetch fails or GitHub changes the page format, the run fails and preserves the last good output. Each validated output is staged and atomically replaced. This site endpoint is not a guaranteed stable API.

The refresh commit is authored by `github-actions[bot]`, keeping the routine stats updates separate from Joel's own contribution activity. The workflow needs write permission only in this public profile repository to save the updated files. It uses no personal access token and has no reason to access any research repository.

## Presentation

The **A year of building** panel uses GitHub's light and dark colors and green contribution levels. The README selects [the light SVG](assets/github-activity-light.svg) or [the dark SVG](assets/github-activity-dark.svg) with a `<picture>` element. Both are generated from the same validated snapshot. [The original SVG path](assets/github-activity.svg) remains a copy of the dark version for existing links.

Each SVG contains its actual values as text, has an accessible title and description, and respects reduced-motion preferences. The contribution counter rolls into place once; its final value is also the static fallback when animation is unavailable or reduced motion is preferred. The card uses local system fonts and requires no scripts, external images, or font downloads. The source calendar is linked from the image for further inspection.

To refresh all variants and their public snapshot, run `python3 scripts/update_activity.py`. To reproduce the assets without fetching new data, run `python3 scripts/update_activity.py --input data/public-activity.json`.

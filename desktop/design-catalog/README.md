# ProductBrain component catalog

This development-only Storybook uses the same StartChoices, record mark and
Paper & Iris CSS as the installed app. The catalog does not launch the
desktop app, make workspace changes or require user data.

From the repository root:

    npm ci --prefix desktop
    npm ci --prefix desktop/design-catalog
    npm run storybook --prefix desktop/design-catalog

Compare Ledger and Tiles Alternative with the same two starting choices.
Check Dark, Narrow Translation, Loading Disabled and Larger Text as separate
variants. To inspect forced colors and missing fonts, use browser media
emulation and block local font resources, then exercise the native radio
group with the keyboard. The local device build uses the Ledger composition:
it keeps both choices in one scan column without introducing additional cards
at desktop or mobile sizes.

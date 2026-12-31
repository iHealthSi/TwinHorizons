# Disclaimer

Twin Horizons is an offline game for Windows and Android. This
repository holds the source for the starter and Twin Horizons Tools, the player handbook and the
changelog. It does not include the game library, game data or saves.


# Contributing to Twin Horizons

Thanks for wanting to help. I have no idea what I'm doing with this. Everything is vibecoded.
if you want to help - find me, and come talk. 

You're welcome to fork, rehost or build on this repository under the [MIT Licence](LICENSE).

## Conduct

Use common sense. Don't be an asshole. That's the whole rule.

This applies wherever you contact the project — on GitHub, by email, or elsewhere.

## Before you open an issue

- Search the existing issues first.
- The game features a reporting feature. Button is alway on. Use it to generate report. reports are stored locally. It's not going to send anything anywhere unless you shose to share it.
- Read [SECURITY.md](SECURITY.md) for what to report privately and what belongs in a public issue.

## What not to send

- No game data, game files or assets. This is not the place to share this sort of things. 
- Check that you don't share your personal information. 
  Reports do not collect it, but always check on your own as well. 
- Only code and text that the project is allowed to publish. Do not copy code from another
  project without its licence.
- Don't send anything malicios either.

## Building and testing

The tools and the starter build with the .NET 10 SDK. Node.js is needed for the tools web script
check. The same checks run on every push and pull request in
[.github/workflows/checks.yml](.github/workflows/checks.yml).

From the repository root:

```powershell
dotnet build starter/TwinHorizonsPC.csproj -c Release
dotnet run --project starter/packer/thpack.csproj -c Release -- selftest
dotnet build modkit/Tools.Web.csproj -c Release
dotnet run --project modkit/tests/Smoke.csproj -c Release
Get-ChildItem modkit/web/*.js | ForEach-Object { node --check $_.FullName }
```

For the optional classic model renderer, see [modkit/README.md](modkit/README.md).

## Pull requests

1. Keep the change focused and describe what it changes and why.
2. If you are using AI, tell it to describe the change in a simple way, so a person can understand it. 
   Then let it add notes for other AI agents.
2. Run the relevant checks, or say which ones you could not run.
3. Fill in the pull request template and link the issue it fixes.
4. Update the documentation when behaviour changes, and [CHANGELOG.md](CHANGELOG.md) when the
   change is visible to players.

By contributing, you agree that your contribution is released under the [MIT Licence](LICENSE).

# Contributing to Twin Horizons

Thanks for wanting to help. Twin Horizons is an offline game for Windows and Android. This
repository holds the source for the starter and Twin Horizons Tools, the player handbook and the
changelog. It does not include the game library, game data or saves.

## Before you open an issue

- Search the existing issues first.
- Use the issue templates. For a bug, say which version you use, on which platform, what you did
  and what happened.
- Report security problems privately, as [SECURITY.md](SECURITY.md) explains.
- Read [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).

## What not to send

- No game data or game files, no saves, no keys, no activation codes.
- No personal information, names or paths from your computer.
- Only code and text that the project is allowed to publish. Do not copy code from another
  project without its licence.
- Do not include anything about story content that has not been released.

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
2. Run the relevant checks, or say which ones you could not run.
3. Fill in the pull request template and link the issue it fixes.
4. Update the documentation when behaviour changes, and [CHANGELOG.md](CHANGELOG.md) when the
   change is visible to players.

By contributing, you agree that your contribution is released under the [MIT Licence](LICENSE).

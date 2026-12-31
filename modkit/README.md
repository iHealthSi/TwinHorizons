# Tools web interface

This folder contains the source for Twin Horizons Tools. Build it with the
.NET 10 SDK. Run the resulting executable to open the tools in your browser.
Select your unpacked v0.2.2 Windows game folder to use the tools.

## What is included

- A browser interface for saves, story, mods, and models.
- A loopback-only .NET server that serves the interface and its API.
- Video export of looping animation to WebM.
- Base-body skin-tone and blush texture corrections, written only into a
  selected mod after confirmation; installed game files are not changed.

## Requirements

- The tools read game data and saves from your local installation.
- To build the optional classic model renderer, use the compatible
  Live2D library from your Windows game install.
- Video export needs FFmpeg with libvpx-vp9 on `PATH`, used offline; no
  network access is needed to export a video.

## File safety

The server listens only on this computer. It checks the request host and
origin, requires a page marker on changes, and limits request size. Export
writes to a temporary file and only returns a finished video once FFmpeg has
succeeded.

## Building

From this folder:

```sh
dotnet build Tools.Web.csproj -c Release
dotnet run --project tests/Smoke.csproj -c Release
```

Run the tools with `dotnet run --project Tools.Web.csproj -c Release`.

For classic model support, append
`-p:ClassicRuntimePath="/absolute/path/to/Live2DUnity.dll"` to the build and
run commands. Use the library from the installed game’s program folder.
The optional library stays in the game installation. The tools load it
from there when the viewer needs it.

To build a standalone Windows executable:

```sh
dotnet publish Tools.Web.csproj -c Release -r win-x64 --self-contained -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true
```

The source is under the [MIT license](../LICENSE). Upstream MIT notices are
in [licenses](licenses/).

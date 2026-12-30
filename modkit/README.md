# Tools web interface

This folder is shared source only. It contains the web interface, the local
server, and video export for the Twin Horizons tools. It is not, by itself, a
complete application.

## What is included

- A browser interface for saves, story, mods, and models, covering both
  FIRST HORIZON and NEXT HORIZON.
- A loopback-only .NET server that serves the interface and its API.
- Video export of looping animation to WebM.
- Base-body skin-tone and blush texture corrections, written only into a
  selected mod after confirmation; installed game files are not changed.

## Requirements

- An installed Twin Horizons tools package (TwinHorizonsTools) is required
  for game-file adapters. This folder does not include those adapters.
- A standalone executable is distributed separately. This folder makes no
  claim that any executable has been published.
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

The smoke test is in `tests/` and is excluded from the library. In the final
layout this folder is named `modkit`.

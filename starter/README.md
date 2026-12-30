# Starter

The small program that a player gets. It holds none of the game: it looks for the game data, asks for the game file when there is none, unpacks it, and then loads the
game out of the data as a library. The same code runs on Windows and Android.

| File | What it does |
|---|---|
| `Start.cs`, `Library.cs` | the start; loads the library `TwinHorizonsGame` from the folder `program` of the data |
| `DataScreen.cs`, `DataSetup.cs` | the first screen: two buttons, one question at a time |
| `Delivery.cs`, `Sha256.cs` | reads the game file, checks it, unpacks it, and goes on where it was stopped |
| `PhoneData.cs`, `PhoneStart.cs` | the same on Android |
| `Letters.cs` | writes new letters before they are drawn |
| `Twin/`, `Logo.cs`, `NightWater.cs` | our logo and the water under it |
| `packer/` | makes a game file from a folder |
| `windows/` | the exe that a player starts, and the launcher of a loose folder |

Build: open the folder in Godot 4.7.2 (.NET), or `dotnet build TwinHorizonsPC.csproj`. Without a game file and its card the first screen has nothing to ask for, and
the start ends with a message.

These files are copied from the game's own repository; a change here is lost with the next copy. Report it as an issue.

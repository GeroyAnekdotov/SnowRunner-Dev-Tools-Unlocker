[![GitHub Downloads](https://img.shields.io/github/downloads/GeroyAnekdotov/SnowRunner-Dev-Tools-Unlocker/total)](https://github.com/GeroyAnekdotov/SnowRunner-Dev-Tools-Unlocker/releases)

# SnowRunner Dev Tools Unlocker

**English** · [Русский](README.ru.md)

A small mod that unlocks SnowRunner’s original developer tools in the single-player campaign, including Hard Mode.

## Features

- Open **Tools → Garage** to customize your truck anywhere on the map. Swap tires, engines, gearboxes, suspension, trailer hitches and other add-ons.
- Use **Create** to spawn trucks and trailers or remove vehicles you’ve spawned from the map.
- Open **Cargoes** to try out different loads.
- Repair and refuel your truck instantly.
- Change the time of day, freeze it and resume the day/night cycle.
- Explore the map with **Free Camera** and check vehicle and debug data under **Information**.
- Create and test mods with **Add Mod** and **Mod manager**. The panel also includes **Reload**.

![The Tools panel in a SnowRunner campaign](docs/dev-tools.png)

## Controls

The panel starts hidden when you load a map.

- **H** shows or hides Dev Tools.
- **Left Shift + H** freezes or resumes the day/night cycle.
- **Tools → Change Time** lets you choose the time of day.

If you’ve remapped the controls, use your clutch key together with the key for hiding Dev Tools.

## Install on Windows x64

1. Back up your saves just in case, then close SnowRunner.
2. [Download the latest release](https://github.com/GeroyAnekdotov/SnowRunner-Dev-Tools-Unlocker/releases/latest). Choose the Windows x64 ZIP under **Assets** and extract it.
3. Run `SnowRunnerDevToolsUnlocker.exe`.

The patcher is a standalone Windows executable (.exe). Windows SmartScreen may show a warning because the file is unsigned and the publisher is unknown. You can read the [source code](unlocker.py) in this repository.

### Patcher menu

When you run the patcher, you’ll see this menu:

```vbnet
SnowRunner Dev Tools Unlocker 0.2.0
1 Verify   2 Install   3 Restore   Enter to exit:
```

- **1 Verify** — Check compatibility and see whether the mod is installed without changing any game files.
- **2 Install** — Back up the original game file and install the mod.
- **3 Restore** — Remove the mod and restore the original game file from the backup.
- **Enter** — Close the patcher.

To install, choose **2 Install**. When the patcher asks for the game folder, press **Enter** to find it automatically or type the path yourself. Once you see **Installed and verified**, you can close the patcher. You don’t need to keep it running while you play.

### Uninstall

Close SnowRunner, run the patcher again and choose **3 Restore**. Press **Enter** to find the game or select the same folder you used during installation.

## Game updates

The patcher adapts to changes in the game files, so it may keep working after updates. If it can’t identify what to change, it stops.

Tested on **Steam Build 26218478**. For single-player use only.

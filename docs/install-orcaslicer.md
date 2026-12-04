# Installing in OrcaSlicer

For a member, on each computer they print from. About two minutes.

## Install

1. **Install OrcaSlicer 2.5.1 or later** and finish its setup wizard. When it asks which printers you have, tick any Bambu Lab printer. One model is enough, and you do not need to own it.
2. **Sign in to Studio Manager** in your web browser and open **Set up OrcaSlicer**. Download the file for your computer.
3. **Close OrcaSlicer**, then run the file. It lists what it will change and asks before it does anything.
4. **Open OrcaSlicer.** A tab opens in your browser. Sign in there. Within a few seconds the printers appear in OrcaSlicer.

You type nothing into OrcaSlicer.

### Running the file

| System | File | How to run it |
|---|---|---|
| Windows | `print-farm-setup.cmd` | Double-click it. If Windows shows "Windows protected your PC", choose **More info**, then **Run anyway** |
| macOS | `print-farm-setup.zip` | Double-click it to unpack it, then double-click `print-farm-setup.command`. macOS refuses the first time. Open **System Settings**, then **Privacy & Security**, and choose **Open Anyway** |
| Linux, OrcaSlicer from Flathub | `print-farm-setup.sh` | In a terminal, run `bash print-farm-setup.sh` |

On a computer the university manages, a policy may forbid running scripts. The installer then says so and installs nothing. Ask the shop's staff.

### What the installer changes

- Puts the plugin in OrcaSlicer's plugin folder and switches it on.
- Approves the permissions the plugin asks for, so OrcaSlicer does not ask you.
- Turns on OrcaSlicer's preference **Use printer agents instead of print hosts**.
- Saves a copy of OrcaSlicer's settings file as `OrcaSlicer.conf.before-print-farm`, once.

## Printing

1. Reserve a printer in Studio Manager, as usual.
2. In OrcaSlicer, select the **Design Hub** preset for that printer's model, slice, and send to the printer.

Studio Manager decides whether the print is sent. If it refuses, OrcaSlicer shows Studio Manager's reason. If a tech must approve the print, a window lists why and waits for you to tick that a tech has approved it.

## Updating

When a newer plugin is available, OrcaSlicer shows a notice with the link **Update now**. Click it, then close and reopen OrcaSlicer. You stay signed in.

If the update cannot be installed, the notice links to the **Set up OrcaSlicer** page instead. Download the file and run it again.

## Signing out

Open OrcaSlicer's Plugins window, expand **Design Hub**, and run **Sign out of the print farm**.

You can also open **Connected Devices** in Studio Manager and press **Disconnect**. Do this if a computer is lost.

## Removing

Close OrcaSlicer and run the downloaded file again with one extra word:

| System | Command |
|---|---|
| Windows | `print-farm-setup.cmd -Uninstall` |
| macOS | `bash print-farm-setup.command --uninstall` |
| Linux | `bash print-farm-setup.sh --uninstall` |

This removes the plugin, its saved data and the stored sign-in. Afterwards, select your usual printer in OrcaSlicer, and disconnect the computer under **Connected Devices** in Studio Manager unless you signed out first.

## If something goes wrong

| What you see | What to do |
|---|---|
| No printers appear | Check that you are signed in and that the tool is one you may reserve. Then run **Reconnect print farm printers** in the Plugins window |
| The Device tab does not open | In Preferences, on the Developer tab, tick **Use printer agents instead of print hosts** |
| "Design Hub cannot sign in: port 47613 on this computer is in use" | Another program is using port 47613. Close it and restart OrcaSlicer |
| The installer says to add a Bambu Lab printer first | Finish OrcaSlicer's setup wizard with a Bambu Lab printer ticked, close OrcaSlicer, and run the installer again |

The plugin's log is `plugin_log.txt`. In OrcaSlicer choose **Help**, then **Show Configuration Folder**, and open `orca_plugins`, `plugin_data`, `print_farm`. The log never holds your name or your sign-in. Do not send anyone `sign_in_token.txt` from the same folder.

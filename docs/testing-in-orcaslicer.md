# Testing in a real OrcaSlicer

The automated tests use a stand-in for OrcaSlicer. Only this checklist shows what the real program does. It takes about 40 minutes, with printers that are on and reachable through Studio Manager.

For each item, note whether it behaved like a Bambu printer, and what differed if not.

1. **Setup and sign-in.** Follow [install-orcaslicer.md](install-orcaslicer.md) on a computer that never had the plugin. OrcaSlicer should ask no permission question. Nothing should show who signed in.
2. **Printers and presets.** Within 30 seconds the preset settles on a **Design Hub** preset. There is one per model, and every farm printer is in the Device tab with no padlock.
3. **Status.** For one printer of each model, compare the Device tab with the printer's own screen: state, progress, layer, time left, temperatures, AMS contents. Turn a printer off and confirm it shows offline.
4. **Filament sync.** Press the sync button on the Prepare tab. It should pick the right filaments without a question.
5. **Sending.** Slice something small and send it. The bar moves, the window closes, the Device tab opens and the printer starts. OrcaSlicer must not freeze, on Windows above all.
6. **Tech approval.** Send a print over one of the limits. A window lists the reasons and keeps **Send** off until the box is ticked.
7. **Build plate warning.** Slice for a plate that is not listed as standard. The warning has its own box.
8. **Refusal.** Send to a printer you have not reserved. The box shows Studio Manager's sentence with **Yes** and **No**. **Yes** opens the reservation page.
9. **Cancel.** Press Cancel while a large file uploads. It stops at once and nothing prints.
10. **Pause, resume, stop.** Each works on your own print. On someone else's print, Studio Manager's refusal is shown.
11. **Camera.** The camera view shows the printer's picture.
12. **Restart.** Restart OrcaSlicer. No browser opens and the printers are still unlocked.
13. **Revoked sign-in.** Press **Disconnect** under Connected Devices in Studio Manager, then send a print. The browser opens to sign in again.
14. **Opening a project.** With a Design Hub preset selected, open a project saved with a stock Bambu preset. The Design Hub preset is selected again.
15. **Updating.** With Studio Manager handing out a newer plugin, one notice offers **Update now**. After clicking it and restarting, the Plugins window shows the new version and the sign-in is kept.
16. **macOS.** Run the installer on a Mac. It has never been run on one.

When the checklist passes in a newer OrcaSlicer release series, raise `TESTED_ORCA_VERSION` in `orca-plugin/print_farm.py`.

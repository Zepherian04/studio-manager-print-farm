# Studio Manager Print Farm

Lets members of a makerspace print to shared Bambu Lab printers from OrcaSlicer, through the reservation they hold in Studio Manager.

Studio Manager is the University of Nebraska's reservation system, `unl/reservations`. This project adds two things to it and changes none of its code.

| Folder | What it is | Language |
|---|---|---|
| [studio-manager-module/](studio-manager-module/) | An add-on that Studio Manager loads. It checks each print against the member's reservation, passes it to the printers and counts the filament | Ruby 2.6 |
| [orca-plugin/](orca-plugin/) | A plugin for OrcaSlicer, with its installers. It shows the shop's printers and sends prints to Studio Manager | Python 3.12, standard library only |

## How it works

```
OrcaSlicer plugin  --HTTPS-->  Studio Manager + module  -->  printer system  -->  printers
```

- A member signs in once, in their own web browser, with the site's usual sign-in.
- The printers they may reserve appear in OrcaSlicer with live status, filament and camera.
- A print is uploaded to Studio Manager. Studio Manager reads the sliced file itself and sends it on only if the member holds a reservation on that printer now and the print fits inside it.
- Studio Manager is the only thing that talks to the printer system. That is either Bambu Fleet Hubs or a Bambuddy server, chosen in Studio Manager's config.
- OrcaSlicer is never told who the member is. It holds an opaque token and nothing else.

The design, the plugin API and the security model are in [docs/DESIGN.md](docs/DESIGN.md).

## Installing

| Who | Guide |
|---|---|
| The Studio Manager administrator | [docs/install-studio-manager.md](docs/install-studio-manager.md) |
| A member, on their own computer | [docs/install-orcaslicer.md](docs/install-orcaslicer.md) |

Members do not need this repository. Studio Manager hands them the plugin and its installer as one file, with the site's address already written in.

## Tests

```sh
python -m unittest discover -s orca-plugin/tests -v
ruby -e 'Dir["studio-manager-module/test/test_*.rb"].each { |file| require File.expand_path(file) }'
```

Both run on every push and pull request. See [.github/workflows/ci.yml](.github/workflows/ci.yml).

## What has and has not been tested

| Tested | How |
|---|---|
| The plugin's logic, its installers and its self-update | Unit tests against a stand-in for OrcaSlicer. The installers run for real against a made-up OrcaSlicer settings folder, on Windows and Linux |
| The module's file readers and the download it builds | Unit tests on Ruby 2.6 |
| The whole flow from sign-in to a finished print | A scripted client against a copy of Studio Manager, real Bambuddy 1.3.1 and simulated printers. That test stack is kept outside this repository |
| Earlier versions of the plugin | Run by hand in OrcaSlicer 2.5.1 on Windows and Linux, up to version 0.8.3 |

Not yet tested:

- This version of the plugin inside a real OrcaSlicer. The checklist is [docs/testing-in-orcaslicer.md](docs/testing-in-orcaslicer.md).
- The macOS installer on a Mac.
- A real Fleet Hub, a production Bambuddy server, or real printers.

## Releases

The plugin's version is the `# version` line in the header of [orca-plugin/print_farm.py](orca-plugin/print_farm.py). Pushing a tag `v` plus that version, such as `v0.10.0`, runs the tests and publishes a GitHub release. A server takes a release with `git pull`, as the admin guide describes.

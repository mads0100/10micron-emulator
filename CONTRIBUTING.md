# Contributing and feedback

This experimental project welcomes reproducible compatibility reports and contributions under [Apache-2.0](LICENSE). Submit them through the [project issue tracker](https://github.com/mads0100/10micron-emulator/issues).

For a useful compatibility report, include the candidate revision, operating system and Python version, client name and version, exact synthetic command sequence, expected and observed responses, and a minimal reproduction. Run `python -B -m unittest discover -v -s tests` and include results and skipped tests. Logs contain peer addresses and command/state data; remove real addresses, credentials, serial numbers, coordinates and other private information before sharing.

For a proposed protocol change, explain the source of the behavior and its redistribution terms, add a focused regression, and distinguish documented behavior from an inference or simulator assumption. Do not include third-party source, documentation or captured personal data without verified rights.

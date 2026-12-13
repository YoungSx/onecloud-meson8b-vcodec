# Minimal full two-view MVC fixture

`mvc-two-view.264` is an 854-byte complete Annex-B MVC stream generated from
original CC0 input patterns. It contains two 320x240 views with nine pictures
each, Level 1.3, subset SPS 1, and anchor/non-anchor L0 references from view 1
to view 0. `mvc-two-view.json` records the fixed source, input SHA, independently
decoded view identities and view/POC order. No S805 hardware result is claimed.

JMVC mirror commit `5a96c1aa777f112582c5beceecb940108c38c87b` builds with
`make release CPP='g++ -include limits -std=gnu++98'`. Reproduce this fixture
using `python3 tests/generate_mvc_fixture.py --jmvc-bin /path/to/JMVC/bin`.
The maintainer-only generator writes into ignored `build/reports/mvc-fixture`.
CI uses the committed minimal input and does not need JMVC or local reports.
The independent decoder produces two 1036800-byte views, each byte-identical
to its encoder reconstruction. Raw references and logs are deliberately excluded.

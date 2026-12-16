# September energy showcase

This Apache-2.0 synthetic pack covers six fictional stations over 30 days. Run
`python samples/energy-showcase/generate.py` from the repository with the project
installed to reproduce its inputs. The importer reads configuration and CSV files.

The usage feed has 180 rows. East-D has a row on September 15 with no usage
measurement. The all-station daily sum is therefore missing on that date.
Station bars and the monthly comparison explicitly filter for reported usage.
The full role sums 179 observations and the restricted role sums 60 observations
from North-A and North-B, without imputing the missing reading.

The closing-meter feed has 179 rows. South-F did not report a closing register on
September 30. The period-end rule uses the register on that exact date and reports
five of six expected stations. September 29 is available in the input and would
give a different value. The independent record-count metric counts all 180 usage
rows, including the row with a missing measurement.

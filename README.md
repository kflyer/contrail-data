# Contrail fleet data

Registration → aircraft type, build date, MSN and line number for airliners. The Contrail flight log app downloads it from **Backup → Update aircraft data**.

- `fleet.txt`: one airframe per line, `REG~TYPE~BUILT~MSN~LN~OPERATOR`. `BUILT` is `YYYY`, `YYYY-MM` or `YYYY-MM-DD`. A leading `c` marks a date estimated from the serial number. A registration that has been carried by several airframes appears once for each of them.
- `fleet-meta.json`: the build date, a timestamp and counts. The app compares these to decide whether an update is newer than what it already has.

The data is rebuilt on the 3rd of every month by `.github/workflows/refresh.yml`, and you can also start a rebuild by hand from the Actions tab.

Sources: the [ADS-B Exchange](https://www.adsbexchange.com) basic aircraft database and the [OpenSky Network](https://opensky-network.org) aircraft database. It's for personal, non-commercial use, with credit to both projects.

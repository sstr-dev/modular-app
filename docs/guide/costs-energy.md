# Costs, energy and smart plugs

[Documentation](../README.md) · [Printers](printers.md) · [Filaments](filaments.md) · [Settings](../reference/settings.md)

Every recorded print gets a cost: material, energy and machine time. Energy can
be measured by a smart plug in Home Assistant, which can also switch the
printer off after a print.

## Print costs

| Part | Calculation |
| --- | --- |
| Material | Grams per tool × price per kg of the tool's [filament profile](filaments.md#filament-profiles), else of the material in the filament library, else the default price. Lengths are converted with the profile's diameter and density, else the default diameter and the material's density |
| Energy | Measured energy of the print (smart plug), else the printer's power draw × print duration, × energy price |
| Machine | Print hours × the printer's machine rate (depreciation, maintenance) |

Defaults are set under **App settings → Costs** (superusers): currency, energy
price per kWh, filament price per kg, default power draw, machine rate per hour
and filament diameter. Power draw and machine rate per printer are set under
**Printer management → Costs & energy → Printers**; empty uses the defaults.

A finished print stores a snapshot of its cost, so later price changes do not
rewrite history. Failed and cancelled prints keep their cost: the material and
time were spent. **Calculate missing** and **Recalculate all** (App settings →
Costs) apply the current prices to recorded prints; prints without measured
energy on printers with a plug are measured first, as far as Home Assistant
still has the history. Costs appear in **Print history**, the printer's *Job history*
tab and the CSV export.

## Smart plugs (Home Assistant)

Connect Home Assistant under **App settings → Home Assistant** (URL and a
long-lived access token; `HOMEASSISTANT_URL`, `HOMEASSISTANT_TOKEN` and
`HOMEASSISTANT_TIMEOUT_SECONDS` in the environment win). **Test** checks the
connection.

Assign a plug per printer under **Printer management → Costs & energy → Smart
plugs**:

| Entity | Use |
| --- | --- |
| Energy entity (`sensor.*`, kWh/Wh) | Measured energy per print |
| Power entity (`sensor.*`, W/kW) | Live power on the dashboard; integrated over the print when there is no energy entity |
| Switch entity (`switch.*`, …) | Switch the printer on and off; required for automatic switch-off |

The backend reads Home Assistant's history when a print closes, so nothing is
captured while printing: the meter's readings at start and end give the
consumption (meter resets are summed across). This also works for prints the
backend saw late and for recalculation, as long as Home Assistant's recorder
keeps the history (default 10 days). Plugs report every few seconds to minutes,
so the last interval of a print can be missing.

Operators (`printers:operate`) switch a plug on or off on the printer page
(`POST /api/v1/printer-dashboard/{id}/power/on|off`); switching off is refused
while the printer prints. A printer that does not report while its plug is off is
shown as switched off, not as an error. The dashboard and fleet overview show live power and energy charts.

## Automatic switch-off

Enable **Switch off after a completed print** on a printer's plug (needs a
switch entity). Once a minute the API
process checks the printer's latest recorded print; the plug is switched off
once when

- the print **completed** at least *delay* minutes ago (default 5),
- the printer reports online and not printing, and
- every hotend is below the temperature limit (default 50 °C).

Failed and cancelled prints leave the printer on for inspection unless
*also after failed or cancelled prints* is set. Printers without a live temperature reading
are never switched off; after three hours the print is no longer considered, so
a printer switched on again by hand stays on. Each switch-off is written to the
printer log and sends `printers.powered_off` (see
[notifications](notifications.md)).

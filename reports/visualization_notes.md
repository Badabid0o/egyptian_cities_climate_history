# Visualization Notes

All figures were generated offline with pandas plotting from local project files. The configured analysis period is 2005–2008; descriptive variation over this short period is not used to claim a warming trend.

## Yearly average TMAX by city

**Finding:** Aswan has the highest multi-year mean of yearly TMAX values (32.96 °C), while Alexandria has the lowest (24.27 °C). The year-to-year variation is descriptive and is not evidence of a warming trend over this short period.

## Hot days for Cairo and Aswan

**Finding:** Aswan has the highest displayed annual count in 2005 (78 days). Ranges across the displayed years are Aswan: 60–78 days; Cairo: 2–12 days; these counts do not establish a trend.

## Cairo monthly TMAX comparison

**Finding:** The largest absolute monthly difference is in Aug: 36.67 °C for 2005–2008 Open-Meteo versus 34.90 °C for Wikipedia (+1.77 °C). The periods and source methods differ, so this is a descriptive comparison rather than a like-for-like trend.

## Missing share before and after cleaning

**Method:** Both before and after shares use 27,759 expected city/source/day slots per column: 9 NOAA and 10 Open-Meteo city series over the complete configured calendar. Absent NOAA dates are included as missing in both calculations.

**Finding:** After cleaning, missing share increases for TMAX; remains unchanged for TMIN, PRCP. Increases total 15 slot(s), while 15 numeric TMAX value(s) were rejected for non-empty QFLAGs; quality rejection can therefore increase missingness rather than reduce it.

## NOAA TMAX before and after cleaning

**Finding:** The raw histogram has 11,774 numeric values spanning 104.0–480.0 tenths of °C, while the cleaned histogram has 11,759 values spanning 10.4–48.0 °C. The difference in counts is 15 rejected TMAX value(s) with QFLAG(s) O; accepted values were converted to degrees Celsius, so the horizontal units intentionally differ.

## Main merge match counts

**Finding:** Matched rows account for 87.62% of the 14,610 merged rows. The figure also shows 0 NOAA-only and 1,809 Open-Meteo-only rows, including the zero category explicitly.

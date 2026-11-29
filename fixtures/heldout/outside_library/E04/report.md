# humanize keeps the capital letters of the input

Reported by: Ines Kowalczyk (ines.kowalczyk@example.com)
Date: 24 November 2026
Library: inflection 0.5.1, Python 3.12

## Summary

We turn the column names of our exports into headings with
`inflection.humanize`. When a column name is written with capital letters,
the heading keeps them. I expected only the first letter of the heading to
be a capital and the rest to be lower case, as it is for lower-case names.

## What I ran

```python
>>> import inflection
>>> inflection.humanize("Employee_Salary")
'Employee Salary'
>>> inflection.humanize("SHIPPING_ADDRESS")
'SHIPPING ADDRESS'
>>> inflection.humanize("POSTAL_CODE")
'POSTAL CODE'
>>> inflection.humanize("ZIP")
'ZIP'
```

## What I expected

```python
'Employee salary'
'Shipping address'
'Postal code'
'Zip'
```

The documentation describes `humanize` as "Capitalize the first word and
turn underscores into spaces". With the output above, every word of
`"Employee_Salary"` stays capitalised and the all-capitals names are not
changed at all, apart from the underscore.

## What still works

Lower-case names are fine:

```python
>>> inflection.humanize("employee_salary")
'Employee salary'
>>> inflection.humanize("author_id")
'Author'
```

## Why it matters to us

About a third of our export columns come from an older system that writes
its column names in capitals. Their headings now look different from all the
others in the same table.

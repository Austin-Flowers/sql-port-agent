# Empty strings and nulls
Oracle stores '' as NULL. A function that ends up with no characters (SUBSTR, REPLACE, TRIM, REGEXP_REPLACE) returns NULL there and '' in Spark. Wrap it: nullif(replace(x, 'a', ''), ''). A comparison with '' is never true in Oracle.

# Concatenation ||
Oracle skips NULLs when it joins text. Spark's || and concat return NULL if any part is NULL. Write concat(coalesce(a, ''), ' ', coalesce(b, '')). If every part can be NULL, wrap the result in nullif(..., '').

# GREATEST and LEAST
Oracle returns NULL as soon as one argument is NULL. Spark ignores NULL arguments. Write CASE WHEN a IS NOT NULL AND b IS NOT NULL THEN greatest(a, b) END.

# ORDER BY and NULL
Oracle puts NULLs last for ASC and first for DESC. Spark does the opposite. Write ORDER BY a NULLS LAST and ORDER BY a DESC NULLS FIRST. The same goes for ORDER BY inside OVER (...).

# DATE columns and TRUNC
An Oracle DATE has a time of day, so it is TIMESTAMP_NTZ in Spark. TRUNC(d) is date_trunc('DAY', d). TRUNC(d, 'MM') is date_trunc('MONTH', d), 'Q' is QUARTER, 'IW' is WEEK, 'YYYY' is YEAR, 'HH24' is HOUR. ROUND(d) goes to the nearest midnight: date_trunc('DAY', d + INTERVAL 12 HOUR). DATE '2024-01-31' in Oracle is midnight: TIMESTAMP_NTZ '2024-01-31 00:00:00'.

# Subtracting dates
In Oracle date - date is a number of days with a fraction. In Spark it is an interval. Write timestampdiff(SECOND, start, end) / 86400 for days, / 3600 for hours. TRUNC(a) - TRUNC(b) is datediff(a, b).

# Adding to dates
d + 1 is d + INTERVAL 1 DAY. d + 1/24 is d + INTERVAL 1 HOUR. d + 5/1440 is d + INTERVAL 5 MINUTE.

# ADD_MONTHS and LAST_DAY
Oracle's ADD_MONTHS turns the last day of a month into the last day of the target month and keeps the time of day. Spark's add_months does neither. Write CASE WHEN to_date(d) = last_day(d) THEN last_day(add_months(d, n)) ELSE add_months(d, n) END. To keep the time, use d + INTERVAL n MONTH, or add (d - date_trunc('DAY', d)) back. LAST_DAY and NEXT_DAY keep the time of day in Oracle and return a plain date in Spark: cast(last_day(d) AS TIMESTAMP_NTZ) + (d - date_trunc('DAY', d)).

# TO_CHAR on a date
Use date_format with Spark's letters: YYYY is yyyy, MM is MM, DD is dd, HH24 is HH, HH is hh, MI is mm, SS is ss, AM is a, MON is upper(date_format(d, 'MMM')), Mon is MMM, FMMonth is MMMM, DY is upper(date_format(d, 'E')), DDD is lpad(dayofyear(d), 3, '0'), D is dayofweek(d), Q is quarter(d). SSSSS is hour(d) * 3600 + minute(d) * 60 + second(d).

# TO_CHAR on a number
TO_CHAR(n) drops trailing zeros: 1.50 becomes 1.5. A cast to STRING keeps them. FM999,990.00 is format_number(n, 2).

# TO_DATE and TO_NUMBER
TO_DATE(text, format) is to_timestamp_ntz(text, spark_format). TO_NUMBER(text) is cast(text AS DECIMAL(38, 10)) or INT.

# TRUNC, ROUND, MOD on numbers
TRUNC(n) is cast(n AS BIGINT). TRUNC(n, 1) is sign(n) * floor(abs(n) * 10) / 10. MOD(a, 0) is a in Oracle and an error in Spark.

# SUBSTR and INSTR
SUBSTR(x, -3) of a text shorter than 3 is NULL in Oracle; Spark returns what there is. Guard it: CASE WHEN length(x) >= 3 THEN substr(x, -3) END. INSTR with four arguments works the same.

# INITCAP
Oracle starts a new word after any character that is not a letter or digit (O'Brien, Smith-Jones). Spark only after whitespace. Split with regexp_extract_all(lower(x), '([a-z0-9]+|[^a-z0-9]+)', 1), upper-case the first letter of each part with transform, and join with array_join(..., '').

# Regular expressions
REGEXP_LIKE(x, p, 'i') is x RLIKE '(?i)p'. REGEXP_SUBSTR(x, p, 1, n) is get(regexp_extract_all(x, '(p)', 1), n - 1), counting from zero. POSIX classes must be spelled out: [[:digit:]] is [0-9], [[:alpha:]] is [A-Za-z].

# Outer joins with (+)
WHERE a.id = b.id(+) is a LEFT JOIN b ON a.id = b.id. A filter with (+), such as b.kind(+) = 'X', belongs in the ON clause. A filter without it stays in WHERE.

# ROWNUM and FETCH FIRST
SELECT * FROM (... ORDER BY x) WHERE ROWNUM <= n is ... ORDER BY x LIMIT n. Rows 6 to 10 are LIMIT 5 OFFSET 5. Put NULLS FIRST or LAST in the ORDER BY, or other rows make the cut. FETCH FIRST n ROWS WITH TIES is rank() <= n in a subquery.

# DUAL and generated rows
Leave FROM dual out. SELECT LEVEL FROM dual CONNECT BY LEVEL <= n is SELECT explode(sequence(1, n)). For dates use explode(sequence(start, stop, INTERVAL 1 DAY)). explode cannot be nested in another expression: put it in a subquery.

# CONNECT BY
Use a recursive CTE: WITH RECURSIVE t(id, depth) AS (SELECT id, 1 FROM x WHERE parent IS NULL UNION ALL SELECT c.id, t.depth + 1 FROM x c JOIN t ON c.parent = t.id) SELECT * FROM t. LEVEL is the depth. SYS_CONNECT_BY_PATH and CONNECT_BY_ROOT are columns carried along. WHERE filters after the walk, so filter in the last SELECT. CONNECT_BY_ISLEAF = 1 is NOT EXISTS a child.

# LISTAGG
listagg works in Spark 4 with WITHIN GROUP, ordered the same way. It returns NULL when there is nothing to join in both.

# KEEP (DENSE_RANK FIRST)
MAX(x) KEEP (DENSE_RANK FIRST ORDER BY d) is MAX(CASE WHEN rk = 1 THEN x END) over a subquery with dense_rank() OVER (PARTITION BY the group ORDER BY d) AS rk. LAST ranks by d DESC.

# PIVOT and UNPIVOT
COUNT in Oracle's PIVOT gives 0 for no rows, Spark's PIVOT gives NULL. Use count_if(status = 'A') AS a_cnt with GROUP BY. UNPIVOT leaves out NULLs in both.

# RATIO_TO_REPORT and window ranges
RATIO_TO_REPORT(x) OVER (w) is x / SUM(x) OVER (w). RANGE BETWEEN 30 PRECEDING over a date is RANGE BETWEEN INTERVAL 30 DAY PRECEDING.

# DECODE, NVL2, LNNVL
decode and nvl2 exist in Spark; decode treats two NULLs as equal in both. LNNVL(c) is NOT coalesce(c, false).

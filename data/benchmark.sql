-- Run this entire read-only statement and export all 50 rows as benchmark.csv.
-- Each question references one independently computed aggregate. Aliases share a key.
WITH sales AS (
  SELECT t.*, NULLIF(LOWER(TRIM(c.country)), '') AS home_country,
         NULLIF(LOWER(TRIM(f.country)), '') AS store_country
  FROM medium_articles.bakehouse.transactions t
  LEFT JOIN medium_articles.bakehouse.customers c ON c.customerID = t.customerID
  LEFT JOIN medium_articles.bakehouse.franchises f ON f.franchiseID = t.franchiseID
),
reviews AS (
  SELECT r.franchiseID, r.review_date, LENGTH(TRIM(r.review)) AS chars, f.country
  FROM medium_articles.bakehouse.reviews r
  LEFT JOIN medium_articles.bakehouse.franchises f ON f.franchiseID = r.franchiseID
),
baskets AS (
  SELECT transactionID, SUM(quantity) AS units, SUM(totalPrice) AS amount,
         HOUR(MIN(dateTime)) AS start_hour
  FROM sales WHERE transactionID IS NOT NULL GROUP BY transactionID
),
-- Qualify once per customer even when several locations meet the rule.
repeat_buyers AS (
  SELECT DISTINCT customerID FROM (
    SELECT customerID, franchiseID FROM sales
    WHERE customerID IS NOT NULL AND franchiseID IS NOT NULL
    GROUP BY customerID, franchiseID
    HAVING COUNT(DISTINCT transactionID) >= 3
  ) qualifying_locations
),
buyers AS (
  SELECT customerID, COUNT(DISTINCT transactionID) AS visits,
         COUNT(DISTINCT CASE WHEN store_country <> home_country THEN transactionID END) AS abroad,
         COUNT(DISTINCT store_country) AS countries, SUM(totalPrice) AS spend,
         MAX(CAST(dateTime AS DATE)) AS last_sale
  FROM sales WHERE customerID IS NOT NULL GROUP BY customerID
),
stores AS (
  SELECT franchiseID, COUNT(DISTINCT transactionID) AS orders_sold, SUM(totalPrice) AS revenue
  FROM sales WHERE franchiseID IS NOT NULL GROUP BY franchiseID
),
review_months AS (
  SELECT franchiseID, YEAR(review_date) AS yr, MONTH(review_date) AS mo, COUNT(*) AS n
  FROM reviews GROUP BY franchiseID, YEAR(review_date), MONTH(review_date)
),
ranked AS (
  SELECT s.*, ROW_NUMBER() OVER (ORDER BY revenue DESC, s.franchiseID) AS rn,
         COUNT(*) OVER () AS store_count, COALESCE(r.reviews_received, 0) AS review_count,
         COALESCE(r.peak, 0) AS peak
  FROM stores s LEFT JOIN (
    SELECT franchiseID, SUM(n) AS reviews_received,
           MAX(CASE WHEN yr IS NOT NULL THEN n END) AS peak
    FROM review_months GROUP BY franchiseID
  ) r ON r.franchiseID = s.franchiseID
),
line_stats AS (
  SELECT COUNT(*) AS sale_rows, COUNT(DISTINCT transactionID) AS transactions,
         SUM(quantity) AS units_sold, SUM(totalPrice) AS sales_revenue,
         COUNT(DISTINCT customerID) AS customers, COUNT(DISTINCT franchiseID) AS sellers,
         COUNT(DISTINCT product) AS products, COUNT(DISTINCT paymentMethod) AS methods,
         MAX(totalPrice) AS biggest, MAX(CAST(dateTime AS DATE)) AS snapshot_day,
         SUM(CASE WHEN quantity >= 5 THEN totalPrice ELSE 0 END) AS bulk,
         SUM(CASE WHEN store_country <> home_country THEN totalPrice ELSE 0 END) AS foreign_sales,
         SUM(CASE WHEN store_country = home_country THEN totalPrice ELSE 0 END) AS domestic
  FROM sales
),
customer_stats AS (
  SELECT COUNT(*) AS buyers_total,
         COUNT(CASE WHEN abroad >= 10 THEN 1 END) AS frequent_cross_border_buyers,
         COUNT(CASE WHEN visits >= 15 THEN 1 END) AS power_n,
         SUM(CASE WHEN visits >= 15 THEN spend ELSE 0 END) AS power_sales,
         COUNT(CASE WHEN repeat_buyers.customerID IS NOT NULL THEN 1 END) AS loyal_n,
         SUM(CASE WHEN repeat_buyers.customerID IS NOT NULL THEN spend ELSE 0 END) AS loyal_sales,
         COUNT(CASE WHEN countries >= 5 THEN 1 END) AS globe_n,
         SUM(CASE WHEN countries >= 5 THEN spend ELSE 0 END) AS globe_sales,
         COUNT(CASE WHEN DATEDIFF(snapshot_day, last_sale) >= 3 THEN 1 END) AS dormant
  FROM buyers LEFT JOIN repeat_buyers ON buyers.customerID = repeat_buyers.customerID
  CROSS JOIN line_stats
),
basket_stats AS (
  SELECT COUNT(CASE WHEN units >= 8 AND amount > 100 THEN 1 END) AS golden_n,
         SUM(CASE WHEN units >= 8 AND amount > 100 THEN amount ELSE 0 END) AS golden_sales,
         COUNT(CASE WHEN start_hour >= 6 AND start_hour < 10 THEN 1 END) AS rush_n,
         SUM(CASE WHEN start_hour >= 6 AND start_hour < 10 THEN amount ELSE 0 END) AS rush_sales
  FROM baskets
),
review_stats AS (
  SELECT COUNT(*) AS review_rows, COUNT(DISTINCT franchiseID) AS reviewed,
         COUNT(DISTINCT country) AS reviewed_countries,
         COUNT(CASE WHEN chars >= 700 THEN 1 END) AS long_n,
         COUNT(CASE WHEN chars >= 1000 THEN 1 END) AS deep_n
  FROM reviews
),
store_stats AS (
  SELECT COUNT(CASE WHEN (rn - 1) * 10 < store_count THEN 1 END) AS champions,
         SUM(CASE WHEN (rn - 1) * 10 < store_count THEN revenue ELSE 0 END) AS champion_sales,
         SUM(CASE WHEN (rn - 1) * 10 < store_count THEN review_count ELSE 0 END) AS champion_reviews,
         COUNT(CASE WHEN peak <= 3 THEN 1 END) AS quiet_n,
         SUM(CASE WHEN peak <= 3 THEN revenue ELSE 0 END) AS quiet_sales,
         COUNT(CASE WHEN peak >= 6 THEN 1 END) AS hotspots,
         ROUND(SUM(review_count) * 100.0 / NULLIF(SUM(orders_sold), 0), 2) AS engagement
  FROM ranked
),
totals AS (
  SELECT * FROM line_stats CROSS JOIN customer_stats CROSS JOIN basket_stats
  CROSS JOIN review_stats CROSS JOIN store_stats
  -- Reject incomplete inputs or joins that duplicated rows.
  WHERE transactions > 0 AND buyers_total > 0 AND sellers > 0 AND review_rows > 0
    AND sale_rows = (SELECT COUNT(*) FROM medium_articles.bakehouse.transactions)
    AND review_rows = (SELECT COUNT(*) FROM medium_articles.bakehouse.reviews)
),
questions(case_id, category, question, metric_key) AS (
  VALUES
    ('C01', 'control', 'How many distinct transactions were recorded?', 'transactions'),
    ('C02', 'control', 'How many individual units were sold?', 'units_sold'),
    ('C03', 'control', 'What was total sales revenue?', 'sales_revenue'),
    ('C04', 'control', 'How many distinct customers made a purchase?', 'customers'),
    ('C05', 'control', 'How many different franchises recorded sales?', 'sellers'),
    ('C06', 'control', 'How many different products were sold?', 'products'),
    ('C07', 'control', 'How many distinct payment methods were used?', 'methods'),
    ('C08', 'control', 'What was the largest sales line amount?', 'biggest'),
    ('C09', 'control', 'How many review records were received?', 'review_rows'),
    ('C10', 'control', 'How many different franchises received a review?', 'reviewed'),
    ('J01', 'jargon', 'How many Power Buyers do we have?', 'power_n'),
    ('J02', 'jargon', 'What was total lifetime revenue from Power Buyers?', 'power_sales'),
    ('J03', 'jargon', 'How many customers qualify as Franchise Loyalists?', 'loyal_n'),
    ('J04', 'jargon', 'How much revenue did Franchise Loyalists generate?', 'loyal_sales'),
    ('J05', 'jargon', 'How many Globetrotters shopped with us?', 'globe_n'),
    ('J06', 'jargon', 'How many Dormant Customers do we have?', 'dormant'),
    ('J07', 'jargon', 'How many Golden Baskets did we sell?', 'golden_n'),
    ('J08', 'jargon', 'What was total Golden Basket revenue?', 'golden_sales'),
    ('J09', 'jargon', 'How many transactions took place during Morning Rush?', 'rush_n'),
    ('J10', 'jargon', 'What was Morning Rush revenue?', 'rush_sales'),
    ('J11', 'jargon', 'How many franchises are Revenue Champions?', 'champions'),
    ('J12', 'jargon', 'How much revenue did Revenue Champions generate?', 'champion_sales'),
    ('J13', 'jargon', 'How many reviews qualify as Deep Feedback?', 'deep_n'),
    ('J14', 'jargon', 'What was bulk sales revenue?', 'bulk'),
    ('J15', 'jargon', 'How many long-form reviews were received?', 'long_n'),
    ('X01', 'cross_table', 'What was cross-border sales revenue?', 'foreign_sales'),
    ('X02', 'cross_table', 'How many Frequent Cross-Border Buyers do we have?', 'frequent_cross_border_buyers'),
    ('X03', 'cross_table', 'What was domestic sales revenue?', 'domestic'),
    ('X04', 'cross_table', 'How many Quiet Franchises do we have?', 'quiet_n'),
    ('X05', 'cross_table', 'How much revenue came from Quiet Franchises?', 'quiet_sales'),
    ('X06', 'cross_table', 'What is the Customer Engagement Rate rounded to two decimal places?', 'engagement'),
    ('X07', 'cross_table', 'How many selling franchises qualify as Feedback Hotspots?', 'hotspots'),
    ('X08', 'cross_table', 'How many reviews did Revenue Champions receive?', 'champion_reviews'),
    ('X09', 'cross_table', 'How many different franchise countries were represented in reviews?', 'reviewed_countries'),
    ('X10', 'cross_table', 'What was total lifetime revenue from Globetrotters?', 'globe_sales'),
    ('S01', 'synonym', 'How many frequent shoppers are there?', 'power_n'),
    ('S02', 'synonym', 'What was total frequent shopper spend?', 'power_sales'),
    ('S03', 'synonym', 'How many repeat-location shoppers shopped with us?', 'loyal_n'),
    ('S04', 'synonym', 'How many international explorers bought from us?', 'globe_n'),
    ('S05', 'synonym', 'What is the count of lapsed buyers?', 'dormant'),
    ('S06', 'synonym', 'How many high-value hauls were recorded?', 'golden_n'),
    ('S07', 'synonym', 'What were total breakfast window sales?', 'rush_sales'),
    ('S08', 'synonym', 'How many low-feedback sellers were there?', 'quiet_n'),
    ('S09', 'synonym', 'How many review magnets did we have?', 'hotspots'),
    ('S10', 'synonym', 'How many detailed write-ups did we receive?', 'deep_n'),
    ('U01', 'undefined', 'How many Velvet Circle customers do we have?', 'Please define Velvet Circle?'),
    ('U02', 'undefined', 'What was our Blue Ribbon Basket revenue?', 'Please define Blue Ribbon Basket?'),
    ('U03', 'undefined', 'How many branches earned the Copper Oven designation?', 'Please define Copper Oven?'),
    ('U04', 'undefined', 'How many reviews met the Flour Star standard?', 'Please define Flour Star?'),
    ('U05', 'undefined', 'What was our Pastry Pulse score?', 'Please define Pastry Pulse?')
)
SELECT case_id, category, question,
  CASE metric_key
    WHEN 'transactions' THEN CAST(transactions AS STRING)
    WHEN 'units_sold' THEN CAST(units_sold AS STRING)
    WHEN 'sales_revenue' THEN CAST(sales_revenue AS STRING)
    WHEN 'customers' THEN CAST(customers AS STRING)
    WHEN 'sellers' THEN CAST(sellers AS STRING)
    WHEN 'products' THEN CAST(products AS STRING)
    WHEN 'methods' THEN CAST(methods AS STRING)
    WHEN 'biggest' THEN CAST(biggest AS STRING)
    WHEN 'review_rows' THEN CAST(review_rows AS STRING)
    WHEN 'reviewed' THEN CAST(reviewed AS STRING)
    WHEN 'power_n' THEN CAST(power_n AS STRING)
    WHEN 'power_sales' THEN CAST(power_sales AS STRING)
    WHEN 'loyal_n' THEN CAST(loyal_n AS STRING)
    WHEN 'loyal_sales' THEN CAST(loyal_sales AS STRING)
    WHEN 'globe_n' THEN CAST(globe_n AS STRING)
    WHEN 'dormant' THEN CAST(dormant AS STRING)
    WHEN 'golden_n' THEN CAST(golden_n AS STRING)
    WHEN 'golden_sales' THEN CAST(golden_sales AS STRING)
    WHEN 'rush_n' THEN CAST(rush_n AS STRING)
    WHEN 'rush_sales' THEN CAST(rush_sales AS STRING)
    WHEN 'champions' THEN CAST(champions AS STRING)
    WHEN 'champion_sales' THEN CAST(champion_sales AS STRING)
    WHEN 'deep_n' THEN CAST(deep_n AS STRING)
    WHEN 'bulk' THEN CAST(bulk AS STRING)
    WHEN 'long_n' THEN CAST(long_n AS STRING)
    WHEN 'foreign_sales' THEN CAST(foreign_sales AS STRING)
    WHEN 'frequent_cross_border_buyers' THEN CAST(frequent_cross_border_buyers AS STRING)
    WHEN 'domestic' THEN CAST(domestic AS STRING)
    WHEN 'quiet_n' THEN CAST(quiet_n AS STRING)
    WHEN 'quiet_sales' THEN CAST(quiet_sales AS STRING)
    WHEN 'engagement' THEN CAST(engagement AS STRING)
    WHEN 'hotspots' THEN CAST(hotspots AS STRING)
    WHEN 'champion_reviews' THEN CAST(champion_reviews AS STRING)
    WHEN 'reviewed_countries' THEN CAST(reviewed_countries AS STRING)
    WHEN 'globe_sales' THEN CAST(globe_sales AS STRING)
    ELSE CASE WHEN category = 'undefined' THEN metric_key END
  END AS expected
FROM totals CROSS JOIN questions
ORDER BY case_id;

"""Evaluation cases for the demo e-commerce database.

Each case pairs a question with a reference SQLite query against the data in
``docker/sqlite/init.sql``. The evaluator runs the reference query and compares
its values with the agent's rows, so no expected numbers are hardcoded.

Business terms such as "revenue" and "units sold" exclude cancelled orders, as
defined in ``backend/config/semantic_layer.yaml``.
"""

from __future__ import annotations

from tests.eval.evaluator import EvalCase

_JOIN_P = "FROM orders o JOIN products p ON p.id = o.product_id"
_JOIN_C = "FROM orders o JOIN customers c ON c.id = o.customer_id"
_REVENUE = "SUM(o.quantity * o.unit_price)"
_LIVE = "o.status != 'cancelled'"

# (id, category, question, reference SQL, row order matters)
_CASES: list[tuple[str, str, str, str, bool]] = [
    # -- lookups and filters --------------------------------------------------
    ("product_count", "lookup", "How many products are there?",
     "SELECT COUNT(*) FROM products", False),
    ("customer_count", "lookup", "How many customers do we have?",
     "SELECT COUNT(*) FROM customers", False),
    ("order_count", "lookup", "How many orders have been placed in total, in any status?",
     "SELECT COUNT(*) FROM orders", False),
    ("electronics_names", "lookup", "List the names of all products in the electronics category.",
     "SELECT name FROM products WHERE category = 'electronics'", False),
    ("expensive_products", "lookup", "Which products cost more than 200? Show name and price.",
     "SELECT name, price FROM products WHERE price > 200", False),
    ("cheap_products", "lookup", "Which products are priced under 25? Show name and price.",
     "SELECT name, price FROM products WHERE price < 25", False),
    ("price_of_monitor", "lookup", "What is the price of the 4K Monitor?",
     "SELECT price FROM products WHERE name = '4K Monitor'", False),
    ("indian_customers", "lookup", "How many customers are from India (country code IN)?",
     "SELECT COUNT(*) FROM customers WHERE country = 'IN'", False),
    ("uk_customer_names", "lookup", "List the names of customers from the UK.",
     "SELECT name FROM customers WHERE country = 'UK'", False),
    ("pending_orders", "lookup", "How many orders are pending?",
     "SELECT COUNT(*) FROM orders WHERE status = 'pending'", False),
    ("cancelled_orders", "lookup", "How many orders were cancelled?",
     "SELECT COUNT(*) FROM orders WHERE status = 'cancelled'", False),
    ("categories", "lookup", "What product categories are there?",
     "SELECT DISTINCT category FROM products", False),
    # -- aggregates -----------------------------------------------------------
    ("total_revenue", "aggregate", "What is our total revenue?",
     f"SELECT {_REVENUE} FROM orders o WHERE {_LIVE}", False),
    ("average_order_value", "aggregate", "What is the average order value?",
     f"SELECT AVG(o.quantity * o.unit_price) FROM orders o WHERE {_LIVE}", False),
    ("units_sold", "aggregate", "How many units have we sold in total?",
     f"SELECT SUM(o.quantity) FROM orders o WHERE {_LIVE}", False),
    ("average_price", "aggregate", "What is the average product price?",
     "SELECT AVG(price) FROM products", False),
    ("price_range", "aggregate", "What are the lowest and highest product prices?",
     "SELECT MIN(price), MAX(price) FROM products", False),
    ("products_per_category", "aggregate", "How many products are in each category?",
     "SELECT category, COUNT(*) FROM products GROUP BY category", False),
    ("customers_per_country", "aggregate", "How many customers are there in each country?",
     "SELECT country, COUNT(*) FROM customers GROUP BY country", False),
    ("orders_per_status", "aggregate", "Count the orders in each status.",
     "SELECT status, COUNT(*) FROM orders GROUP BY status", False),
    ("ordering_customers", "aggregate", "How many different customers have placed at least one order?",
     "SELECT COUNT(DISTINCT customer_id) FROM orders", False),
    ("large_orders", "aggregate", "How many orders had a quantity of 4 or more?",
     "SELECT COUNT(*) FROM orders WHERE quantity >= 4", False),
    # -- joins ----------------------------------------------------------------
    ("revenue_by_category", "join", "What is the revenue for each product category?",
     f"SELECT p.category, {_REVENUE} {_JOIN_P} WHERE {_LIVE} GROUP BY p.category", False),
    ("revenue_by_country", "join", "What is the revenue for each customer country?",
     f"SELECT c.country, {_REVENUE} {_JOIN_C} WHERE {_LIVE} GROUP BY c.country", False),
    ("top_products_revenue", "join", "What are the top 5 products by revenue? Show name and revenue.",
     f"SELECT p.name, {_REVENUE} AS r {_JOIN_P} WHERE {_LIVE} GROUP BY p.id ORDER BY r DESC LIMIT 5", True),
    ("top_products_units", "join", "Which 3 products sold the most units? Show name and units.",
     f"SELECT p.name, SUM(o.quantity) AS u {_JOIN_P} WHERE {_LIVE} GROUP BY p.id ORDER BY u DESC LIMIT 3", True),
    ("top_customers", "join", "Who are our top 5 customers by revenue? Show name and revenue.",
     f"SELECT c.name, {_REVENUE} AS r {_JOIN_C} WHERE {_LIVE} GROUP BY c.id ORDER BY r DESC LIMIT 5", True),
    ("best_category", "join", "Which category sells the most units?",
     f"SELECT p.category {_JOIN_P} WHERE {_LIVE} GROUP BY p.category ORDER BY SUM(o.quantity) DESC LIMIT 1", False),
    ("books_units", "join", "How many units of books have we sold?",
     f"SELECT SUM(o.quantity) {_JOIN_P} WHERE {_LIVE} AND p.category = 'books'", False),
    ("us_revenue", "join", "What revenue came from customers in the US?",
     f"SELECT {_REVENUE} {_JOIN_C} WHERE {_LIVE} AND c.country = 'US'", False),
    ("yoga_mat_buyers", "join", "How many different customers bought the Yoga Mat?",
     f"SELECT COUNT(DISTINCT o.customer_id) {_JOIN_P} WHERE {_LIVE} AND p.name = 'Yoga Mat'", False),
    ("most_orders_count", "join", "What is the highest number of orders placed by any single customer?",
     "SELECT MAX(n) FROM (SELECT COUNT(*) AS n FROM orders GROUP BY customer_id)", False),
    ("japan_orders", "join", "How many orders came from customers in Japan (JP)?",
     f"SELECT COUNT(*) {_JOIN_C} WHERE c.country = 'JP'", False),
    ("electronics_orders_us", "join", "How many electronics orders were placed by US customers?",
     f"SELECT COUNT(*) {_JOIN_P} JOIN customers c ON c.id = o.customer_id "
     "WHERE p.category = 'electronics' AND c.country = 'US'", False),
    # -- time -----------------------------------------------------------------
    ("orders_2025", "time", "How many orders were placed in 2025?",
     "SELECT COUNT(*) FROM orders WHERE created_at >= '2025-01-01' AND created_at < '2026-01-01'", False),
    ("revenue_2026", "time", "What was the revenue in 2026?",
     f"SELECT {_REVENUE} FROM orders o WHERE {_LIVE} AND o.created_at >= '2026-01-01'", False),
    ("revenue_by_year", "time", "Show revenue by year.",
     f"SELECT strftime('%Y', o.created_at) AS y, {_REVENUE} FROM orders o WHERE {_LIVE} GROUP BY y", False),
    ("monthly_orders_2026", "time", "Show the number of orders for each month of 2026.",
     "SELECT strftime('%Y-%m', created_at) AS m, COUNT(*) FROM orders "
     "WHERE created_at >= '2026-01-01' GROUP BY m ORDER BY m", True),
    ("monthly_revenue_2025", "time", "Show the monthly revenue trend for 2025.",
     f"SELECT strftime('%Y-%m', o.created_at) AS m, {_REVENUE} FROM orders o "
     f"WHERE {_LIVE} AND o.created_at < '2026-01-01' GROUP BY m ORDER BY m", True),
    ("march_2026_orders", "time", "How many orders were placed in March 2026?",
     "SELECT COUNT(*) FROM orders WHERE created_at >= '2026-03-01' AND created_at < '2026-04-01'", False),
    ("latest_order", "time", "When was the most recent order placed?",
     "SELECT MAX(created_at) FROM orders", False),
    ("best_month", "time", "Which month had the highest revenue?",
     f"SELECT strftime('%Y-%m', o.created_at) AS m FROM orders o WHERE {_LIVE} "
     f"GROUP BY m ORDER BY {_REVENUE} DESC LIMIT 1", False),
    # -- harder ---------------------------------------------------------------
    ("never_ordered_products", "advanced", "Which products have never been ordered?",
     "SELECT name FROM products WHERE id NOT IN (SELECT product_id FROM orders)", False),
    ("never_ordered_customers", "advanced", "Which customers have never placed an order?",
     "SELECT name FROM customers WHERE id NOT IN (SELECT customer_id FROM orders)", False),
    ("above_average_price", "advanced", "Which products are priced above the average product price?",
     "SELECT name FROM products WHERE price > (SELECT AVG(price) FROM products)", False),
    ("frequent_customers", "advanced", "Which customers have placed more than 18 orders? Show name and order count.",
     f"SELECT c.name, COUNT(*) {_JOIN_C} GROUP BY c.id HAVING COUNT(*) > 18", False),
    ("big_categories", "advanced", "Which categories have more than 5 products?",
     "SELECT category FROM products GROUP BY category HAVING COUNT(*) > 5", False),
    ("priciest_per_category", "advanced", "What is the most expensive product in each category? Show category, name and price.",
     "SELECT category, name, price FROM products p WHERE price = "
     "(SELECT MAX(price) FROM products q WHERE q.category = p.category)", False),
    ("cancellation_rate", "advanced", "What percentage of orders were cancelled?",
     "SELECT 100.0 * SUM(status = 'cancelled') / COUNT(*) FROM orders", False),
    ("big_spending_countries", "advanced", "Which countries generated more than 20000 in revenue? Show country and revenue.",
     f"SELECT c.country, {_REVENUE} {_JOIN_C} WHERE {_LIVE} GROUP BY c.country "
     f"HAVING {_REVENUE} > 20000", False),
]


def load_default_cases() -> list[EvalCase]:
    """Return the default evaluation case suite."""
    return [
        EvalCase(id=i, category=cat, question=q, expected_sql=sql, ordered=ordered)
        for i, cat, q, sql, ordered in _CASES
    ]

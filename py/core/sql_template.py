# ================================================================================
# GENERAL
# ================================================================================

SQL_BRAND_LIST = f"""
SELECT 
    brand, 
    brand_id, 
    COUNT(*) AS total_brand 
FROM newly_gemini_dev 
GROUP BY brand, brand_id 
ORDER BY brand_id ASC;
"""

SQL_BRAND_LIST_STATUS = f"""
SELECT
    brand,
    brand_id,
    SUM(CASE WHEN status = 'A' THEN 1 ELSE 0 END) AS A,
    SUM(CASE WHEN status = 'X' THEN 1 ELSE 0 END) AS X,
    SUM(CASE WHEN status = 'R' THEN 1 ELSE 0 END) AS R,
    SUM(CASE WHEN status = 'D' THEN 1 ELSE 0 END) AS D,
    SUM(CASE WHEN status = 'H' THEN 1 ELSE 0 END) AS H,
    COUNT(*) AS total_brand
FROM
    newly_gemini_dev
GROUP BY
    brand,
    brand_id
ORDER BY
    brand_id ASC;
"""


# ================================================================================
# PRODUCT ERROR / ISSUE
# ================================================================================

SQL_WEIGHT_UNDER_MINIMUM = f"""
SELECT 
    SUM(CASE WHEN status = 'A' THEN 1 ELSE 0 END) AS A, 
    SUM(CASE WHEN status = 'X' THEN 1 ELSE 0 END) AS X, 
    SUM(CASE WHEN status = 'R' THEN 1 ELSE 0 END) AS R, 
    SUM(CASE WHEN status = 'D' THEN 1 ELSE 0 END) AS D, 
    SUM(CASE WHEN status = 'H' THEN 1 ELSE 0 END) AS H, 
    COUNT(*) AS total_products 
FROM newly_gemini_dev 
WHERE 
    weight < 0.1 
    AND company_id = 2;
"""

SQL_PRODUCT_TITLE_UNRICHED = f"""
SELECT 
    company_id, 
    SUM(CASE WHEN status = 'A' THEN 1 ELSE 0 END) AS A, 
    SUM(CASE WHEN status = 'X' THEN 1 ELSE 0 END) AS X, 
    SUM(CASE WHEN status = 'R' THEN 1 ELSE 0 END) AS R, 
    SUM(CASE WHEN status = 'D' THEN 1 ELSE 0 END) AS D, 
    SUM(CASE WHEN status = 'H' THEN 1 ELSE 0 END) AS H, 
    COUNT(*) AS total_products 
FROM newly_gemini_dev 
WHERE 
    product NOT LIKE '%|%' 
    AND company_id IN (1, 2) 
GROUP BY company_id 
ORDER BY company_id;
"""
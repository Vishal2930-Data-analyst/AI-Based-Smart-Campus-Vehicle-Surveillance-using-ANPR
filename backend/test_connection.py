from config.database import get_db_connection

try:
    conn = get_db_connection()
    print("✅ Successfully connected to the database!")
    
    cursor = conn.cursor()
    cursor.execute("SHOW TABLES;")
    tables = cursor.fetchall()
    
    print("\nTables found in your database:")
    for table in tables:
        print("-", table[0])
    
    cursor.close()
    conn.close()
    
except Exception as e:
    print("❌ Connection failed!")
    print("Error:", e)
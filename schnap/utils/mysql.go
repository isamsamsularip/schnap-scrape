package utils

import (
	"crypto/sha256"
	"database/sql"
	"fmt"
	"os"
	"strconv"
	"strings"

	"encoding/binary"
	"encoding/json"

	_ "github.com/go-sql-driver/mysql"
)

func InitMysqlDB() (*sql.DB, error) {

	db, err := sql.Open("mysql", fmt.Sprintf("%s:%s@tcp(%s:%s)/%s?multiStatements=true",
		os.Getenv("DB_USER"),
		os.Getenv("DB_PASSWORD"),
		os.Getenv("DB_HOST"),
		os.Getenv("DB_PORT"),
		os.Getenv("DB_DATABASE")))

	if err != nil {
		return nil, fmt.Errorf("failed to open database: %v", err)
	}

	// Test the connection
	if err := db.Ping(); err != nil {
		return nil, fmt.Errorf("failed to connect to database: %v", err)
	}

	return db, nil
}
func stringToUint256(theString string) uint64 {
	hash := sha256.Sum256([]byte(theString))

	theUint256 := binary.BigEndian.Uint64(hash[:8])

	return theUint256
}

func hashUrl(url string) int {
	i := int(stringToUint256(url))
	if i < 0 {
		return i * -1
	}
	return i
}

func InsertMysqlRecords(db *sql.DB, host string, data map[string]string) (err error) {

	query := `
	INSERT INTO curations (
		sku, source, url_hash, title, description,images, brand, synced, attachments
	) VALUES `
	var bucket []string
	var x int
	for k, v := range data {
		Iterate(&x)
		var entry DbData
		err = json.Unmarshal([]byte(v), &entry)
		hash := hashUrl(k)

		if hash <= 0 {
			hash = hash * -1
		}

		if entry.Attachments != "null" {
			entry.Attachments = "'" + entry.Attachments + "'"
		}

		bucket = append(bucket,
			`( 
			'`+(entry.Sku)+`',
			'`+k+`', 
			`+strconv.Itoa(hash)+`,
			'`+entry.Title+`', 
			'`+entry.Description+`', 
			'`+entry.Images+`',
			'`+entry.Brand+`',
			false,
			`+entry.Attachments+`
			)`)

		if x == len(data) || x%100 == 0 {
			ss := strings.Join(bucket, ",")
			_, err := db.Exec(query + ss + " ON DUPLICATE KEY UPDATE sku = VALUES(sku), title = VALUES(title), description = VALUES(description), images = VALUES(images), attachments = VALUES(attachments)")

			if err != nil {
				fmt.Println("ERROR: ", err)
				return err
			}
			bucket = nil
		}
	}

	return err
}

type DbData struct {
	Id                     string
	Source                 string
	Sku                    string
	Title                  string
	Description            string
	Images                 string
	CuratedTitle           string
	CgptResponse           string
	CuratedHtmlDescription string
	CuratedHtmlCategory    string
	CuratedFeatures        string
	Brand                  string
	Attachments            string
	Synced                 int
}

func Sanitize(s string) string {
	return strings.ReplaceAll(s, "'", "&#39;")
}

func UpdateColumnByID(db *sql.DB, tableName, columnName string, value interface{}, id int) error {
	// Construct the SQL query with placeholders
	query := fmt.Sprintf("UPDATE %s SET %s = ? WHERE id = ?", tableName, columnName)

	// Execute the query
	result, err := db.Exec(query, value, id)
	if err != nil {
		return fmt.Errorf("failed to execute query: %w", err)
	}

	// Check how many rows were affected
	rowsAffected, err := result.RowsAffected()
	if err != nil {
		return fmt.Errorf("failed to fetch rows affected: %w", err)
	}

	if rowsAffected == 0 {
		return fmt.Errorf("no rows updated (id: %d)", id)
	}

	return nil
}

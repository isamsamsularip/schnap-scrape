package curator

import (
	"database/sql"
	"html/template"
	"log"
	"net/http"
	"strconv"
)

// Entry structure as before
type Entry struct {
	ID                     int
	SKU                    sql.NullString
	Source                 sql.NullString
	Title                  sql.NullString
	Description            sql.NullString
	CuratedTitle           sql.NullString
	CuratedHTMLDescription sql.NullString
	Images                 sql.NullString
	Synced                 bool
	CreatedAt              sql.NullString
	UpdatedAt              sql.NullString
	Attachments            sql.NullString
	CSC_ID                 sql.NullString
}

func add(a, b int) int {
	return a + b
}

func sub(a, b int) int {
	return a - b
}

func renderEntriesPage(w http.ResponseWriter, r *http.Request, db *sql.DB) {
	// Default page and page size
	page := 1
	pageSize := 10

	// Parse page and page size from query parameters (if provided)
	if p := r.URL.Query().Get("page"); p != "" {
		if parsedPage, err := strconv.Atoi(p); err == nil && parsedPage > 0 {
			page = parsedPage
		}
	}
	if ps := r.URL.Query().Get("pageSize"); ps != "" {
		if parsedPageSize, err := strconv.Atoi(ps); err == nil && parsedPageSize > 0 {
			pageSize = parsedPageSize
		}
	}

	// Calculate the offset
	offset := (page - 1) * pageSize

	// Query the total number of rows
	var totalNumRow int
	err := db.QueryRow(`SELECT COUNT(*) FROM curations`).Scan(&totalNumRow)
	if err != nil {
		http.Error(w, "Failed to count rows", http.StatusInternalServerError)
		log.Printf("Count query error: %v", err)
		return
	}

	// Query the entries from the database with LIMIT and OFFSET for paging
	query := `
		SELECT ID, sku, source, title, description, curated_title, curated_html_description, synced, created_at, updated_at 
		FROM curations 
		ORDER BY created_at DESC 
		LIMIT ? OFFSET ?
	`
	rows, err := db.Query(query, pageSize, offset)
	if err != nil {
		http.Error(w, "Database query failed", http.StatusInternalServerError)
		log.Printf("Query error: %v", err)
		return
	}
	defer rows.Close()

	// Parse the rows into a slice of entries
	var entries []Entry
	for rows.Next() {
		var entry = new(Entry)
		var synced int

		err := rows.Scan(
			&entry.ID,
			&entry.SKU,
			&entry.Source,
			&entry.Title,
			&entry.Description,
			&entry.CuratedTitle,
			&entry.CuratedHTMLDescription, &synced, &entry.CreatedAt, &entry.UpdatedAt)
		if err != nil {
			http.Error(w, "Failed to parse database rows", http.StatusInternalServerError)
			log.Printf("Row scan error: %v", err)
			return
		}
		entry.Synced = synced == 1
		entries = append(entries, *entry)
	}

	// Load the template from file
	templatePath := "schnap/template/curator_list.html"

	funcMap := template.FuncMap{
		"add": add,
		"sub": sub,
	}

	tmpl, err := template.New("curator_list.html").Funcs(funcMap).ParseFiles(templatePath)
	if err != nil {
		http.Error(w, "Template parsing failed", http.StatusInternalServerError)
		log.Printf("Template error: %v", err)
		return
	}

	// Pass the paging info along with the entries to the template
	totalPages := (totalNumRow + pageSize - 1) / pageSize // Calculate total pages
	data := struct {
		Entries    []Entry
		Page       int
		PageSize   int
		TotalPages int
		TotalRows  int
	}{
		Entries:    entries,
		Page:       page,
		PageSize:   pageSize,
		TotalPages: totalPages,
		TotalRows:  totalNumRow,
	}

	err = tmpl.Execute(w, data)
	if err != nil {
		http.Error(w, "Template rendering failed", http.StatusInternalServerError)
		log.Printf("Template rendering error: %v", err)
	}
}

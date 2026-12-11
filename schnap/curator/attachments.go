package curator

import (
	"fmt"
	"log"
	"net/http"
)

func extractTableName(table string) string {
	switch table {
	case "hager_com_au":
		return "hager_com_au"
	case "martec_australia_com_au":
		return "martec_australia_com_au"
	case "matelec_australia_com_au":
		return "matelec_australia_com_au"
	case "wattmaster_com_au":
		return "wattmaster_com_au"
	default:
		return "curations"
	}
}

func (h HttpHandler) AttachmentsListHandler(w http.ResponseWriter, r *http.Request) {

	_, loggedIn := checkLoginCookie(r)
	if !loggedIn {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		w.WriteHeader(http.StatusUnauthorized)
		fmt.Fprint(w, "Unauthorized. Please <a href=\"/login\">log in</a>.")
		return
	}

	content := "no data to export"
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	table := "curations"
	if r.URL.Query().Get("table") != "" {
		table = extractTableName(r.URL.Query().Get("table"))
		query := `SELECT sku, "en", csc_id, attachments FROM ` + table + ` WHERE attachments is not null and csc_id > 0`

		rows, err := h.db.Query(query)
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

			err := rows.Scan(
				&entry.SKU,
				&entry.CuratedHTMLDescription,
				&entry.CSC_ID,
				&entry.Attachments,
			)
			if err != nil {
				http.Error(w, "Failed to parse database rows", http.StatusInternalServerError)
				log.Printf("Row scan error: %v", err)
				return
			}
			entries = append(entries, *entry)

		}

		if len(entries) != 0 {

			content = `Product code;Product id;Language;Vendor;Arttachments
`
			for _, entry := range entries {
				content += entry.SKU.String + ";" + entry.CSC_ID.String + ";" + entry.CuratedHTMLDescription.String + ";new products;" + entry.Attachments.String + `
`
			}

			w.Header().Set("Content-Disposition", "attachment; filename=attachment_"+table+".csv")
			w.Header().Set("Content-Type", "application/octet-stream")
		}
	} else {
		content = `
		<p>this form will export all attachments from the selected table. exported enties only shown the product that already pushed to cs-cart.<p>
		<br>
		<p>select the table to export:</p>
		<form method="GET" action="">
		<select name="table">
			<option value="hager_com_au">Hager</option>
			<option value="martec_australia_com_au">Martec</option>
			<option value="matelec_australia_com_au">Matelec</option>
			<option value="wattmaster_com_au">Wattmaster</option>
			<option value="curations">Others</option>
		</select><button type="submit">Select Table</button>
		</form>
		`
	}

	w.WriteHeader(http.StatusOK)
	fmt.Fprint(w, content)

}

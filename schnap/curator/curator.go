package curator

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"html/template"
	"log"
	"net/http"
	"os"
	"strconv"
	"strings"
	"time"

	"anu.xxx/colly/schnap/scrapper"
	"github.com/gorilla/mux"
	"github.com/joho/godotenv"
)

type LoginPageData struct {
	ErrorMessage string
}

// loadEnv loads environment variables from the .env file.
func loadEnv() {
	err := godotenv.Load()
	if err != nil {
		log.Fatalf("Error loading .env file: %v", err)
	}
}

// parseCredentials parses the CREDENTIALS environment variable into a map of username:password pairs.
func parseCredentials() map[string]string {
	credentials := os.Getenv("CREDENTIALS")
	credsMap := make(map[string]string)

	if credentials == "" {
		log.Println("No credentials found in the environment.")
		return credsMap
	}

	userPassPairs := strings.Split(credentials, ",")
	for _, pair := range userPassPairs {
		parts := strings.Split(pair, ":")
		if len(parts) == 2 {
			user := strings.TrimSpace(parts[0]) // Clean up whitespace
			pass := strings.TrimSpace(parts[1])
			credsMap[user] = pass
		}
	}

	return credsMap
}

// setLoginCookie sets a cookie to store login information.
func setLoginCookie(w http.ResponseWriter, username string) {
	expiration := time.Now().Add(24 * time.Hour)
	cookie := http.Cookie{
		Name:     "login",
		Value:    username,
		Expires:  expiration,
		HttpOnly: true,
	}
	http.SetCookie(w, &cookie)
}

// checkLoginCookie checks if the user is logged in by verifying the cookie.
func checkLoginCookie(r *http.Request) (string, bool) {
	cookie, err := r.Cookie("login")
	if err != nil || cookie.Value == "" {
		return "", false
	}
	return cookie.Value, true
}
func (h HttpHandler) LoginHandler(w http.ResponseWriter, r *http.Request) {
	creds := parseCredentials()

	switch r.Method {
	case http.MethodGet:
		// Check login cookie
		_, loggedIn := checkLoginCookie(r)
		if loggedIn {
			// Redirect to /curate if already logged in
			http.Redirect(w, r, "/curate", http.StatusSeeOther)
			return
		}

		// Render the login form
		tmpl, err := template.New("login").Parse(`
			<!DOCTYPE html>
			<html lang="en">
			<head>
				<meta charset="UTF-8">
				<meta name="viewport" content="width=device-width, initial-scale=1.0">
				<title>Login</title>
			</head>
			<body>
				<h1>Login</h1>
				{{if .ErrorMessage}}
					<p style="color: red;">{{.ErrorMessage}}</p>
				{{end}}
				<form method="POST" action="/login">
					<label for="username">Username:</label><br>
					<input type="text" id="username" name="username" required><br>
					<label for="password">Password:</label><br>
					<input type="password" id="password" name="password" required><br><br>
					<input type="submit" value="Login">
				</form>
			</body>
			</html>
		`)
		if err != nil {
			http.Error(w, "Failed to load template", http.StatusInternalServerError)
			return
		}

		data := LoginPageData{}
		if errMessage := r.URL.Query().Get("error"); errMessage != "" {
			data.ErrorMessage = "Invalid username or password"
		}

		w.WriteHeader(http.StatusOK)
		tmpl.Execute(w, data)

	case http.MethodPost:
		// Handle login attempt
		username := r.FormValue("username")
		password := r.FormValue("password")

		if creds[username] == password {
			setLoginCookie(w, username)
			http.Redirect(w, r, "/curate", http.StatusSeeOther)
		} else {
			http.Redirect(w, r, "/login?error=1", http.StatusSeeOther)
		}

	default:
		http.Error(w, "Method not allowed", http.StatusMethodNotAllowed)
	}
}

// curateHandler handles the /curate route.
func (h HttpHandler) CurateHandler(w http.ResponseWriter, r *http.Request) {
	switch r.Method {
	case http.MethodGet:
		_, loggedIn := checkLoginCookie(r)
		if !loggedIn {
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			w.WriteHeader(http.StatusUnauthorized)
			fmt.Fprint(w, "Unauthorized. Please <a href=\"/login\">log in</a>.")
			return
		}

		renderEntriesPage(w, r, h.db)
		return

	case http.MethodPost:
		// Check login cookie
		username, loggedIn := checkLoginCookie(r)
		if !loggedIn {
			http.Error(w, "Unauthorized. Please log in.", http.StatusUnauthorized)
			return
		}

		fmt.Println("Referer:", r.Header.Get("Referer"))
		r.ParseForm()
		enrich := r.Form.Get("enrich")
		if enrich != "" {
			enrichID, err := strconv.Atoi(enrich)
			if err != nil {
				http.Error(w, "Invalid enrich ID", http.StatusBadRequest)
				return
			}
			scrapper.EnhanceEntry(h.db, enrichID)

			http.Redirect(w, r, r.Header.Get("Referer"), http.StatusSeeOther)
			return
		}

		response := map[string]string{
			"status":  "success",
			"message": fmt.Sprintf("Curate data received successfully by user: %s", username),
		}

		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusOK)
		json.NewEncoder(w).Encode(response)

	default:
		http.Error(w, "Method not allowed", http.StatusMethodNotAllowed)
	}
}

type HttpHandler struct {
	db *sql.DB
}

func NewHttpHandler(db *sql.DB) *HttpHandler {
	return &HttpHandler{db}
}

func RunCurator(db *sql.DB) {

	r := mux.NewRouter()

	// Routes
	httpHandler := NewHttpHandler(db)
	r.HandleFunc("/login", httpHandler.LoginHandler).Methods("GET", "POST")
	r.HandleFunc("/curate", httpHandler.CurateHandler).Methods("GET", "POST")
	r.HandleFunc("/attachments", httpHandler.AttachmentsListHandler).Methods("GET")

	// Start the server
	port := os.Getenv("CURATOR_PORT")
	if port == "" {
		port = "8080"
	}

	fmt.Printf("Server running on port %s\n", port)
	log.Fatal(http.ListenAndServe(":"+port, r))
}

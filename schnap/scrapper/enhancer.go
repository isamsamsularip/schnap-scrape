package scrapper

import (
	"bytes"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"strconv"
	"strings"
	"sync"
	"time"

	"anu.xxx/colly/app/models"
	utils "anu.xxx/colly/schnap/utils"
	_ "github.com/go-sql-driver/mysql"
	"github.com/joho/godotenv"
)

type Payload struct {
	Content string `json:"content"`
	ID      string `json:"id"`
}

func Enhancer(db *sql.DB) {
	// Load environment variables
	time.Sleep(5 * time.Second)
	fmt.Print("loading enhancer env")
	err := godotenv.Load()
	if err != nil {
		log.Fatalf("Error loading .env file: %v", err)
	}

	// Query to fetch records
	query := `
		SELECT id, title, source, description
		FROM curations
		WHERE cgpt_response IS NULL
		ORDER BY id ASC
		LIMIT 1
	`

	results, err := parseCurations(db, query)

	startTime := time.Now()
	var wg sync.WaitGroup

	// Concurrency using Goroutines
	for _, result := range results {
		wg.Add(1)
		fmt.Println("got record", result.ID, result.Title)
		func(recordID int, title string) {
			defer wg.Done()
			processRecord(db, result)
		}(result.ID, result.Title)
	}

	wg.Wait()
	fmt.Printf("Enrichment complete! Time taken: %.2f seconds\n", time.Since(startTime).Seconds())
}

func parseCurations(db *sql.DB, query string) (results []models.Curation, err error) {
	rows, err := db.Query(query)
	if err != nil {
		log.Fatalf("Error executing query: %v", err)
		return results, err
	}
	defer rows.Close()

	for rows.Next() {
		var id int
		var title, source, description string

		err := rows.Scan(&id, &title, &source, &description)
		if err != nil {
			log.Printf("Error scanning row: %v", err)
			continue
		}

		results = append(results, models.Curation{
			ID:          id,
			Title:       title,
			Source:      source,
			Description: description,
		})
	}
	return results, nil
}

func processRecord(db *sql.DB, result models.Curation) (res models.Curation, err error) {
	sourceURL := result.Source
	description := result.Description
	title := result.Title
	recordID := result.ID
	content := fmt.Sprintf(`
		on this Link: '%s'
		i got description: '%s'
		that product name is: '%s'
		Generate an array of valid JSON objects for the product on :
		18. 'categories': []string (must have at least one!)
		1. 'technical_specifications': [array].
		2. 'meta_description': string, with a concise product summary.
		3. 'meta_title': string for SEO purposes.
		4. 'key_features': [array]
		5. 'environmental_benefits': [array] (nullable)
		6. 'warranty_information' : string
		7. 'professional_installation_requirements.
		8. 'applications': [array]
		9. 'australian_standards_compliance': [array]
		10. dimensions_mm':
			'length': string,
			'height': string,
			'width': string
		11. 'packaging_dimensions_mm': 
			'length': string,
			'height': string,
			'width': string
		12. 'available_colors' : [array] (nullable).
		13. 'brand' : string
		14. 'weight_kg' : string
		15. 'weight_gr' : string
		16. 'alternatively_known_as': string
		17. 'SKU' : string (must have!)
		...
		`, sourceURL, description, title)

	payload := Payload{
		Content: content,
		ID:      strconv.Itoa(recordID),
	}

	payloadBytes, err := json.Marshal(payload)
	if err != nil {
		log.Printf("Error marshaling payload for record %d: %v", recordID, err)
		return
	}

	cgptHost := os.Getenv("CGPT_HOST")
	req, err := http.NewRequest("POST", cgptHost, bytes.NewBuffer(payloadBytes))
	if err != nil {
		log.Printf("Error creating request for record %d: %v", recordID, err)
		return
	}
	req.Header.Set("Content-Type", "application/json")

	client := &http.Client{}
	resp, err := client.Do(req)
	if err != nil {
		log.Printf("Error sending request for record %d: %v", recordID, err)
		return
	}
	defer resp.Body.Close()

	if resp.StatusCode == http.StatusOK {
		var responseBody models.ResponseBody
		err = json.NewDecoder(resp.Body).Decode(&responseBody)
		if err != nil {
			log.Printf("Error decoding response for record %d: %v", recordID, err)
			return
		}

		if len(responseBody.Choices) > 0 {
			content := responseBody.Choices[0].Message.Content

			// Update database
			updateQuery := `
				UPDATE curations
				SET cgpt_response = ?
				WHERE id = ?
			`

			_, err = db.Exec(updateQuery, content, recordID)
			if err != nil {
				log.Printf("Error updating record %d: %v", recordID, err)
				return
			}

			log.Printf("Record %d updated successfully!", recordID)
		}
	} else {
		log.Printf("Failed request for record %d. Status code: %d", recordID, resp.StatusCode)
	}

	res = result

	res.ParsedCgptResponse = content

	return
}

func getRecordFeature(db *sql.DB, result models.Curation, featObj string) (res models.Curation, err error) {
	sourceURL := result.Source
	description := result.Description
	title := result.Title
	recordID := result.ID
	content := fmt.Sprintf(`
		on this Link: '%s',
		the product name is: '%s',
		the description of product is: '%s'.

		Generate an valid json object for the product info with this template exactly like this:
		'%s'

		dont make return to be an array, make it an object
		
		`, sourceURL, title, description, featObj)

	payload := Payload{
		Content: content,
		ID:      strconv.Itoa(recordID),
	}

	payloadBytes, err := json.Marshal(payload)
	if err != nil {
		log.Printf("Error marshaling payload for record %d: %v", recordID, err)
		return
	}

	cgptHost := os.Getenv("CGPT_HOST")
	req, err := http.NewRequest("POST", cgptHost, bytes.NewBuffer(payloadBytes))
	if err != nil {
		log.Printf("Error creating request for record %d: %v", recordID, err)
		return
	}
	req.Header.Set("Content-Type", "application/json")

	client := &http.Client{}
	fmt.Println("sending request Feature")
	resp, err := client.Do(req)
	if err != nil {
		log.Printf("Error sending request Feature for record %d: %v", recordID, err)
		return
	}
	defer resp.Body.Close()

	var body string

	if resp.StatusCode == http.StatusOK {
		var responseBody models.ResponseBody
		err = json.NewDecoder(resp.Body).Decode(&responseBody)
		if err != nil {
			log.Printf("Error decoding response for record %d: %v", recordID, err)
			return
		}

		if len(responseBody.Choices) > 0 {
			body = responseBody.Choices[0].Message.Content
			fmt.Println("cgpt response Feature: ", responseBody)
		}
	} else {
		log.Printf("Failed request for record %d. Status code: %d", recordID, resp.StatusCode)
	}

	res = result

	res.CuratedFeatures = body

	return
}

func getCGPTParamByID(db *sql.DB, id int) (results []models.Curation, err error) {
	query := `
		SELECT id, title, source, description
		FROM curations
		WHERE 1 
		AND id = ` + strconv.Itoa(id)

	results, err = parseCurations(db, query)
	return
}

func getEntryCategory(db *sql.DB, entryID int) (categoryText string, categoryPath string, categoryID string, err error) {
	cmd, err := RunPythonWithVenv("category_selector.py", []string{strconv.Itoa(entryID)})
	if err != nil {
		fmt.Println(err)
		return
	}

	out := string(cmd.Out)
	extractCategory(out, &categoryText, &categoryPath, &categoryID, err)

	return
}

func extractCategory(out string, categoryText *string, categoryPath *string, categoryID *string, err error) {
	//print(f"*|*|*{category}==&&=={score:.4f}==&&=={cat_id}|*_*_*|")
	lineSeparator := "*|*|*"
	ending := "|*_*_*|"
	valueSeparator := "==&&=="
	subCatSeparator := " >> "

	lines := strings.Split(out, lineSeparator)
	if len(lines) < 2 {
		err = errors.New("category none matched 1:" + out)
		return
	}

	topCat := lines[1:][0]
	splitted := strings.Split(strings.ReplaceAll(topCat, ending, ""), valueSeparator)
	if len(splitted) < 3 {
		err = errors.New("category none matched 2:" + topCat)
		return
	}

	splitedPath := strings.Split(splitted[0], subCatSeparator)
	categoryFeat := splitedPath[len(splitedPath)-1]
	if len(splitedPath) > 3 {
		categoryFeat = splitedPath[2]
	}
	*categoryText = strings.Trim(categoryFeat, " ")
	*categoryPath = strings.Trim(splitted[0], " ")
	*categoryID = strings.Trim(splitted[2], " ")

	return
}

func getCategoryFeature(categoryText string) (feature []string, err error) {
	jsonFile, err := os.Open("feature_map.json")
	if err != nil {
		fmt.Println(err)
	}
	fmt.Println("Successfully Opened feature_map.json")
	defer jsonFile.Close()

	byteValue, _ := io.ReadAll(jsonFile)
	holder := make(map[string][]string)
	json.Unmarshal(byteValue, &holder)
	for k, v := range holder {
		if k == categoryText {
			feature = v
			break
		}
	}

	return
}

func EnhanceEntry(db *sql.DB, entryID int) (cgptRes models.Curation, err error) {

	results, _ := getCGPTParamByID(db, entryID)
	if len(results) == 0 || err != nil {
		fmt.Println(err)
		return
	}

	feature, err := putFeature(db, entryID, results[0])

	fmt.Println("feature product: ", feature, ", error: ", err)

	cgptRes, err = processRecord(db, results[0])
	if err != nil {
		fmt.Println(err)
		return
	}

	return
}

func putFeature(db *sql.DB, entryID int, result models.Curation) (featureReturn string, err error) {

	categoryText, categoryPath, categoryID, err := getEntryCategory(db, entryID)
	fmt.Println(categoryText, categoryPath, categoryID, err)

	featureSet, err := getCategoryFeature(categoryText)
	fmt.Println("feature libraries: ", featureSet)
	if err != nil || len(featureSet) == 0 {
		fmt.Println(err)
		return
	}

	featureObj := new(models.FeatureSet)
	for _, feature := range featureSet {
		featureObj.Features = append(featureObj.Features, models.Feature{Name: feature, Value: "{replace this with the value info of the key}"})
	}

	featObj, err := json.Marshal(featureObj)
	if err != nil {
		fmt.Println(err)
		return
	}

	cgptFeat, err := getRecordFeature(db, result, string(featObj))

	if err == nil {
		err = utils.UpdateColumnByID(db, "curations", "curated_features", cgptFeat.CuratedFeatures, cgptFeat.ID)
		if err != nil {
			fmt.Println(err)
		}
	}
	featureReturn = cgptFeat.CuratedFeatures
	return
}

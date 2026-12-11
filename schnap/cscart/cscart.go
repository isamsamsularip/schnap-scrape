package cscart

import (
	"bytes"
	"database/sql"
	"fmt"
	"io"
	"log"
	"net/http"
	"strconv"
	"strings"
	"time"

	"encoding/json"

	"anu.xxx/colly/schnap/curator"
	"anu.xxx/colly/schnap/utils"
)

var api_url = "https://newproducts%40schnap.com.au:v05HV5UrT56yOT1irB3e38BI03V496T8@schnap.com.au/api.php"

func Init() {

	utils.LoadEnv()
	db, err := utils.InitMysqlDB()

	if err != nil {
		log.Println(err)
		return
	}
	submitFirstProduct(db)
}

func submitFirstProduct(db *sql.DB) {
	query := `select ID, sku, source, title, description, curated_title, curated_html_description, images, synced, created_at, updated_at from curations where synced=0 limit 1`
	rows, err := db.Query(query)
	if err != nil {
		log.Printf("Query error: %v", err)
		return
	}
	entries := []curator.Entry{}
	defer rows.Close()
	for rows.Next() {
		var entry = new(curator.Entry)
		var synced int

		err := rows.Scan(
			&entry.ID,
			&entry.SKU,
			&entry.Source,
			&entry.Title,
			&entry.Description,
			&entry.CuratedTitle,
			&entry.CuratedHTMLDescription,
			&entry.Images,
			&synced,
			&entry.CreatedAt,
			&entry.UpdatedAt,
		)
		if err != nil {
			log.Printf("Row scan error: %v", err)
			return
		}
		entry.Synced = synced == 1
		entries = append(entries, *entry)
	}

	var prod = entries[0].SKU.String + " " + currentYmdHis()
	imgs := entries[0].Images.String
	image := strings.Split(imgs, ",")
	var main string
	var images []string
	if len(image) > 0 {

		for i, link := range image {
			if i == 0 {
				main = `{
						"object_type": "product",
						"detailed": {
							"object_type": "product",
							"type": "M",
							"image_path": "` + strings.TrimSpace(link) + `",
							"alt": "This is where the alt text for the image goes."
						}
					}`
				continue
			}
			images = append(images, `{
				"object_type": "product",
				"detailed": {
					"object_type": "product",
					"type": "A",
					"image_path": "`+strings.TrimSpace(link)+`",
					"alt": "This is where the alt text for the image `+strconv.Itoa(i)+` goes."
				}
			}`)
		}
	}

	var send_data = `
		{
			"product": "` + prod + `",
			"category_ids": "3508",
			"price": "1000",
			"image_pairs": [
					` + strings.Join(images, ",") + `
				]
			,
			"main_pair": ` + main + `
		}
		
	`
	fmt.Println(entries[0].Source)
	fmt.Println(send_data)
	resp, err := http.Post(api_url+"/vendors/17233/products?_d=products", "application/json", bytes.NewBuffer([]byte(send_data)))
	if err != nil {
		fmt.Println(err)
	}
	defer resp.Body.Close()

	bodyBytes, err := io.ReadAll(resp.Body)
	if err != nil {
		panic(err)
	}
	bodyString := string(bodyBytes)
	fmt.Println(bodyString)

	csc := CsCartREsp{}
	json.Unmarshal(bodyBytes, &csc)
	if csc.ProductID > 0 {
		getProduct(strconv.Itoa(csc.ProductID))
	}

	fmt.Println(resp.StatusCode)

}

type CsCartREsp struct {
	ProductID int `json:"product_id"`
}

func getProduct(id string) {
	resp, err := http.Get(api_url + "/vendors/17233/products" + id + "?_d=products")
	if err != nil {
		fmt.Println(err)
	}
	defer resp.Body.Close()

	bodyBytes, err := io.ReadAll(resp.Body)
	if err != nil {
		panic(err)
	}
	bodyString := string(bodyBytes)
	fmt.Println(bodyString)
}

func currentYmdHis() string {
	// Get the current time
	now := time.Now()

	// Format the time to yyyymmddhhiiss
	return now.Format("20060102150405")
}

func getCategories() string {
	resp, err := http.Get(api_url + "?_d=categories&items_per_page=3000")
	if err != nil {
		fmt.Println(err)
	}
	defer resp.Body.Close()

	// if resp.StatusCode == http.StatusOK {
	bodyBytes, err := io.ReadAll(resp.Body)
	if err != nil {
		panic(err)
	}
	bodyString := string(bodyBytes)
	fmt.Println(bodyString)
	return bodyString
	// }
	// return ""
}

func addProduct() string {
	message := `{
					"product": "Vendor's Product Name",
					"category_ids": "166",
					"price": "1000"
				}`
	resp, err := http.Post("https://newproducts%40schnap.com.au:v05HV5UrT56yOT1irB3e38BI03V496T8@schnap.com.au/api.php?_d=products", "application/json", bytes.NewBuffer([]byte(message)))
	if err != nil {
		fmt.Println(err)
	}
	defer resp.Body.Close()

	if resp.StatusCode == http.StatusOK {
		bodyBytes, err := io.ReadAll(resp.Body)
		if err != nil {
			panic(err)
		}
		bodyString := string(bodyBytes)
		fmt.Println(bodyString)
		return bodyString
	}
	return ""
}
func getProducts() string {
	resp, err := http.Get("https://newproducts%40schnap.com.au:v05HV5UrT56yOT1irB3e38BI03V496T8@schnap.com.au/api.php?_d=products")
	if err != nil {
		fmt.Println(err)
	}
	defer resp.Body.Close()

	if resp.StatusCode == http.StatusOK {
		bodyBytes, err := io.ReadAll(resp.Body)
		if err != nil {
			panic(err)
		}
		bodyString := string(bodyBytes)
		fmt.Println(bodyString)
		return bodyString
	}
	return ""
}

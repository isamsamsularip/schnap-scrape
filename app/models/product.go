package models

import (
	"encoding/json"
	"log"
	"time"

	"anu.xxx/colly/app/utils"
	"github.com/gin-gonic/gin"
)

type Product struct {
	ID                     int         `gorm:"primaryKey" json:"id"`
	CSC_ID                 int         `gorm:"type:int" json:"csc_id"`
	Brand_ID               int         `gorm:"type:int" json:"brand_id"`
	SKU                    string      `gorm:"size:255;not null" json:"sku"`
	Brand                  string      `gorm:"size:255;not null" json:"brand"`
	Source                 string      `gorm:"size:512;not null" json:"source"`
	UrlHash                string      `gorm:"type:decimal(65,0);unsigned;unique" json:"-"`
	Title                  string      `gorm:"size:255;not null" json:"title"`
	Description            string      `gorm:"type:text" json:"description"`
	MainCategory           string      `gorm:"type:text" json:"main_category"`
	SubCategory            string      `gorm:"type:text" json:"sub_category"`
	Images                 string      `gorm:"type:text" json:"images"`
	Price1                 float32     `gorm:"type:float" json:"price1"`
	Price2                 float32     `gorm:"type:float" json:"price2"`
	Price3                 float32     `gorm:"type:float" json:"price3"`
	CSC_REQUEST            string      `gorm:"type:text" json:"csc_request"`
	CgptResponse           string      `gorm:"type:json" json:"-"`
	CategoryScore          string      `gorm:"type:json" json:"-"`
	CuratedTitle           string      `gorm:"size:255" json:"curated_title"`
	CuratedHTMLDescription string      `gorm:"type:text" json:"curated_html_description"`
	CuratedFeatures        string      `gorm:"type:text" json:"curated_features"`
	Attachments            string      `gorm:"type:longtext" json:"attachments"`
	Synced                 bool        `gorm:"default:false" json:"synced"`
	CreatedAt              *time.Time  `gorm:"type:timestamp;default:CURRENT_TIMESTAMP" json:"created_at"`
	UpdatedAt              *time.Time  `gorm:"type:timestamp;default:CURRENT_TIMESTAMP on update CURRENT_TIMESTAMP" json:"updated_at"`
	ParsedCgptResponse     interface{} `gorm:"-" json:"cgpt_response"`
	ParsedCategoryScore    interface{} `gorm:"-" json:"category_score"`
}

type ProductResponse struct {
	Status  string  `json:"status"`
	Message string  `json:"message"`
	Data    Product `json:"data"`
}

type ProductsResponse struct {
	Status     string     `json:"status"`
	Message    string     `json:"message"`
	Data       []Product  `json:"data"`
	Pagination Pagination `json:"pagination"`
}

type Pagination struct {
	CurrentPage int `json:"current_page"`
	LastPage    int `json:"last_page"`
	PerPage     int `json:"per_page"`
	Total       int `json:"total"`
}

func (model *Product) TableName() string {
	//return "products"
	//return "martec_australia_com_au"
	//return "matelec_australia_com_au"
	//return "hager_com_au"
	//return "wattmaster_com_au"
	//return "matchmaster_com_au"
	//return "brilliant_lighting_com_au"
	//return "brilliant_trade_com_au"
	//return "transco_net_au"
	//return "bovara_com_au"
	return "fantech_com_au"
	//return "havit_com_au"
	//return "3a_lighting_com_au"
	//return "clipsal_com"
	//return "connected_switchgear_com_au"
	//return "nhp_com_au"
	//return "sal_net_au"
	//return "curations"
}

func (model *Product) Find(c *gin.Context) *ProductResponse {

	var product Product

	db, err := utils.DB()

	if err != nil {
		log.Fatalf("failed to connect to database: %v", err)
	}

	if err := db.Table(model.TableName()).Where("id = ?", c.Param("id")).First(&product).Error; err != nil {
		log.Fatalf("failed to query %v", err)
	}

	var cgptParsed interface{}
	if err := json.Unmarshal([]byte(product.CgptResponse), &cgptParsed); err != nil {
		log.Printf("failed to parse CgptResponse: %v", err)
	}

	product.ParsedCgptResponse = cgptParsed

	var categoryScoreParsed interface{}
	if err := json.Unmarshal([]byte(product.CategoryScore), &categoryScoreParsed); err != nil {
		log.Printf("failed to parse CategoryScore: %v", err)
	}

	product.ParsedCategoryScore = categoryScoreParsed

	return &ProductResponse{
		Status:  "success",
		Message: "Products fetched successfully",
		Data:    product,
	}
}

func (model *Product) FindAll(c *gin.Context) *ProductsResponse {
	var products []Product
	var total int64

	db, err := utils.DB()
	if err != nil {
		log.Fatalf("failed to connect to database: %v", err)
	}

	if err := db.Table(model.TableName()).Count(&total).Error; err != nil {
		log.Fatalf("failed to count products: %v", err)
	}

	page, perPage, offset := utils.Pagination(total, c)

	if err := db.Table(model.TableName()).Limit(perPage).Offset(offset).Find(&products).Error; err != nil {
		log.Fatalf("failed to query products: %v", err)
	}

	// Calculate last page
	lastPage := int(total) / perPage
	if total%int64(perPage) > 0 {
		lastPage++
	}

	for i, product := range products {
		var cgptParsed interface{}
		if err := json.Unmarshal([]byte(product.CgptResponse), &cgptParsed); err != nil {
			log.Printf("failed to parse CgptResponse: %v", err)
		}
		products[i].ParsedCgptResponse = cgptParsed
	}

	return &ProductsResponse{
		Status:  "success",
		Message: "Products fetched successfully",
		Data:    products,
		Pagination: Pagination{
			CurrentPage: page,
			LastPage:    lastPage,
			PerPage:     perPage,
			Total:       int(total),
		},
	}
}

func (model *Product) PostInsert(c *gin.Context) *ProductResponse {
	input := utils.ParseForm(c)

	product := Product{
		Title:       input["title"].(string),
		Description: input["description"].(string),
		SKU:         input["sku"].(string),
		Brand:       input["brand"].(string),
		Source:      input["source"].(string),
	}

	db, err := utils.DB()
	if err != nil {
		log.Fatalf("failed to connect to database: %v", err)
	}

	if err := db.Select("title", "description", "sku", "brand", "source").Create(&product).Error; err != nil {
		log.Printf("failed to insert product: %v", err)
		return &ProductResponse{
			Status:  "error",
			Message: "Failed to insert product",
			Data:    Product{},
		}
	}

	return &ProductResponse{
		Status:  "success",
		Message: "Product inserted successfully",
		Data:    product,
	}
}

func (model *Product) PutUpdate(c *gin.Context) *ProductResponse {
	input := utils.ParseForm(c)

	updatedProduct := Product{}

	if curatedHTMLDescription, ok := input["curated_html_description"].(string); ok {
		updatedProduct.CuratedHTMLDescription = curatedHTMLDescription
	}

	if CSCID, ok := input["csc_id"].(float64); ok {
		updatedProduct.CSC_ID = int(CSCID)
	}

	db, err := utils.DB()
	if err != nil {
		log.Fatalf("failed to connect to database: %v", err)
	}

	// Find the existing product
	var product Product
	if err := db.First(&product, "id = ?", c.Param("id")).Error; err != nil {
		log.Printf("product not found: %v", err)
		return &ProductResponse{
			Status:  "error",
			Message: "Product not found",
			Data:    Product{},
		}
	}

	query := db.Debug().Model(&product).Updates(&updatedProduct)
	log.Printf(query.Statement.SQL.String())

	// Perform the update
	if err := query.Error; err != nil {
		log.Printf("failed to update product: %v", err)
		return &ProductResponse{
			Status:  "error",
			Message: "Failed to update product",
			Data:    Product{},
		}
	}

	// Return the updated product
	return &ProductResponse{
		Status:  "success",
		Message: "Product updated successfully",
		Data:    product,
	}
}

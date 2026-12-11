package models

import (
	"encoding/json"
	"log"
	"time"

	"anu.xxx/colly/app/utils"
	"github.com/gin-gonic/gin"
)

type Curation struct {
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
	CuratedHTMLDescription string      `gorm:"type:text" json:"curated_description"`
	CuratedFeatures        string      `gorm:"type:text" json:"curated_features"`
	Attachments            string      `gorm:"type:longtext" json:"attachments"`
	Synced                 bool        `gorm:"default:false" json:"synced"`
	CreatedAt              *time.Time  `gorm:"type:timestamp;default:CURRENT_TIMESTAMP" json:"created_at"`
	UpdatedAt              *time.Time  `gorm:"type:timestamp;default:CURRENT_TIMESTAMP on update CURRENT_TIMESTAMP" json:"updated_at"`
	ParsedCgptResponse     interface{} `gorm:"-" json:"cgpt_response"`
}

type Attachment struct {
	Label string `json:"label"`
	URL   string `json:"url"`
}

type CurationResponse struct {
	Status  string   `json:"status"`
	Message string   `json:"message"`
	Data    Curation `json:"data"`
}

type CurationsResponse struct {
	Status     string     `json:"status"`
	Message    string     `json:"message"`
	Data       []Curation `json:"data"`
	Pagination Pagination `json:"pagination"`
}

type ResponseBody struct {
	Choices []struct {
		Message struct {
			Content string `json:"content"`
		} `json:"message"`
	} `json:"choices"`
}

type Feature struct {
	Name  string
	Value string
}

type FeatureSet struct {
	Features []Feature
}

func (model *Curation) TableName() string {
	return "curations"
}

func (model *Curation) Find(c *gin.Context) *CurationResponse {

	var curation Curation

	db, err := utils.DB()

	if err != nil {
		log.Fatalf("failed to connect to database: %v", err)
	}

	if err := db.Table("curations").Where("id = ?", c.Param("id")).First(&curation).Error; err != nil {
		log.Fatalf("failed to query %v", err)
	}

	var cgptParsed interface{}
	if err := json.Unmarshal([]byte(curation.CgptResponse), &cgptParsed); err != nil {
		log.Printf("failed to parse CgptResponse: %v", err)
	}

	curation.ParsedCgptResponse = cgptParsed.([]any)[0]

	return &CurationResponse{
		Status:  "success",
		Message: "Curations fetched successfully",
		Data:    curation,
	}
}

func (model *Curation) FindAll(c *gin.Context) *CurationsResponse {
	var curations []Curation
	var total int64

	db, err := utils.DB()
	if err != nil {
		log.Fatalf("failed to connect to database: %v", err)
	}

	if err := db.Table("curations").Count(&total).Error; err != nil {
		log.Fatalf("failed to count curations: %v", err)
	}

	page, perPage, offset := utils.Pagination(total, c)

	if err := db.Table("curations").Limit(perPage).Offset(offset).Find(&curations).Error; err != nil {
		log.Fatalf("failed to query curations: %v", err)
	}

	// Calculate last page
	lastPage := int(total) / perPage
	if total%int64(perPage) > 0 {
		lastPage++
	}

	for i, curation := range curations {
		var cgptParsed interface{}
		if err := json.Unmarshal([]byte(curation.CgptResponse), &cgptParsed); err != nil {
			log.Printf("failed to parse CgptResponse: %v", err)
		}
		curations[i].ParsedCgptResponse = cgptParsed.([]any)[0]
	}

	return &CurationsResponse{
		Status:  "success",
		Message: "Curations fetched successfully",
		Data:    curations,
		Pagination: Pagination{
			CurrentPage: page,
			LastPage:    lastPage,
			PerPage:     perPage,
			Total:       int(total),
		},
	}
}

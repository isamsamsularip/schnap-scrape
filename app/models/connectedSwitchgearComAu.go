package models

import "time"

type ConnectedSwitchgearComAu struct {
	ID                     int         `gorm:"primaryKey" json:"id"`
	CSC_ID                 int         `gorm:"type:int" json:"csc_id"`
	Brand_ID               int         `gorm:"type:int" json:"brand_id"`
	SKU                    string      `gorm:"size:255;not null" json:"sku"`
	Brand                  string      `gorm:"size:255;not null" json:"brand"`
	Source                 string      `gorm:"size:512;not null;unsigned;unique" json:"source"`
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

func (model *ConnectedSwitchgearComAu) TableName() string {
	return "connected_switchgear_com_au"
}

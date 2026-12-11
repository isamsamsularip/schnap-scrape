package migration

import (
	"fmt"
	"log"

	"anu.xxx/colly/app/models"
	"anu.xxx/colly/app/utils"
	_ "github.com/go-sql-driver/mysql"
	"gorm.io/gorm"
)

var db *gorm.DB

func RefreshTables() {
	db, err := utils.DB()
	if err != nil {
		log.Fatalf("failed to connect to database: %v", err)
	}

	fmt.Println("Dropping all tables...")
	db.Migrator().DropTable(&models.Curation{})
	db.Migrator().DropTable(&models.MartecAustraliaComAu{})
	db.Migrator().DropTable(&models.MatelecAustraliaComAu{})
	db.Migrator().DropTable(&models.HagerComAu{})
	db.Migrator().DropTable(&models.WattmasterComAu{})
	db.Migrator().DropTable(&models.MatchmasterComAu{})
	db.Migrator().DropTable(&models.BrilliantLightingComAu{})
	db.Migrator().DropTable(&models.TranscoNetAu{})
	db.Migrator().DropTable(&models.BovaraComAu{})
	db.Migrator().DropTable(&models.FantechComAu{})
	db.Migrator().DropTable(&models.HavitComAu{})
	db.Migrator().DropTable(&models.TaLightingComAu{})
	db.Migrator().DropTable(&models.PierliteAustraliaComAu{})
	db.Migrator().DropTable(&models.NhpComAu{})
	db.Migrator().DropTable(&models.ClipsalCom{})
	db.Migrator().DropTable(&models.BrilliantTradeComAu{})
	db.Migrator().DropTable(&models.ConnectedSwitchgearComAu{})
	db.Migrator().DropTable(&models.SalNetAu{})
	db.Migrator().DropTable(&models.RepelecComAu{})

	Migrate(db)
}

func Migrate(db *gorm.DB) {
	var err error
	if db == nil {
		db, err = utils.DB()
		if err != nil {
			log.Fatalf("failed to connect to database: %v", err)
		}
	}

	createTables(db)
	createViews(db)
}

func createTables(db *gorm.DB) {
	if err := db.AutoMigrate(
		&models.Curation{},
		&models.MartecAustraliaComAu{},
		&models.MatelecAustraliaComAu{},
		&models.HagerComAu{},
		&models.WattmasterComAu{},
		&models.MatchmasterComAu{},
		&models.BrilliantLightingComAu{},
		&models.TranscoNetAu{},
		&models.BovaraComAu{},
		&models.FantechComAu{},
		&models.HavitComAu{},
		&models.TaLightingComAu{},
		&models.PierliteAustraliaComAu{},
		&models.NhpComAu{},
		&models.ClipsalCom{},
		&models.BrilliantTradeComAu{},
		&models.ConnectedSwitchgearComAu{},
		&models.SalNetAu{},
		&models.RepelecComAu{},
	); err != nil {
		log.Fatal("Error during migration:", err)
	}

	fmt.Println("Tables created/updated successfully.")
}

func createViews(db *gorm.DB) {
	field := "csc_id, brand_id, sku, brand, source, url_hash, title, description, main_category, sub_category, images, cgpt_response, category_score, curated_title, curated_html_description, curated_features, synced, created_at, updated_at, attachments, csc_request"
	sql := fmt.Sprintf(
		`
			CREATE OR REPLACE VIEW products AS
			SELECT 
				ROW_NUMBER() OVER (ORDER BY title) AS id, combined.*
			FROM (
				SELECT `+field+` FROM %s
				UNION ALL
				SELECT `+field+` FROM %s
				UNION ALL
				SELECT `+field+` FROM %s
				UNION ALL
				SELECT `+field+` FROM %s
				UNION ALL
				SELECT `+field+` FROM %s
				UNION ALL
				SELECT `+field+` FROM %s
				UNION ALL
				SELECT `+field+` FROM %s
				UNION ALL
				SELECT `+field+` FROM %s
				UNION ALL
				SELECT `+field+` FROM %s
				UNION ALL
				SELECT `+field+` FROM %s
				UNION ALL
				SELECT `+field+` FROM %s
				UNION ALL
				SELECT `+field+` FROM %s
				UNION ALL
				SELECT `+field+` FROM %s
				UNION ALL
				SELECT `+field+` FROM %s
				UNION ALL
				SELECT `+field+` FROM %s
				UNION ALL
				SELECT `+field+` FROM %s
				UNION ALL
				SELECT `+field+` FROM %s
				UNION ALL
				SELECT `+field+` FROM %s
			) AS combined;
		`,
		(&models.HagerComAu{}).TableName(),
		(&models.MartecAustraliaComAu{}).TableName(),
		(&models.MatelecAustraliaComAu{}).TableName(),
		(&models.WattmasterComAu{}).TableName(),
		(&models.MatchmasterComAu{}).TableName(),
		(&models.BrilliantLightingComAu{}).TableName(),
		(&models.TranscoNetAu{}).TableName(),
		(&models.BovaraComAu{}).TableName(),
		(&models.FantechComAu{}).TableName(),
		(&models.HavitComAu{}).TableName(),
		(&models.TaLightingComAu{}).TableName(),
		(&models.PierliteAustraliaComAu{}).TableName(),
		(&models.NhpComAu{}).TableName(),
		(&models.ClipsalCom{}).TableName(),
		(&models.BrilliantTradeComAu{}).TableName(),
		(&models.ConnectedSwitchgearComAu{}).TableName(),
		(&models.SalNetAu{}).TableName(),
		(&models.RepelecComAu{}).TableName(),
	)

	if err := db.Exec(sql).Error; err != nil {
		log.Fatal("Error creating view:", err)
	}

	fmt.Println("View 'products' created/updated successfully.")
}

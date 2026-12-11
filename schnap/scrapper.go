package schnap

import (
	"database/sql"
	"sync"

	"anu.xxx/colly/schnap/curator"
	"anu.xxx/colly/schnap/scrapper"
	"anu.xxx/colly/schnap/utils"
)

func RunScraper(db *sql.DB) {
	var wg sync.WaitGroup
	// go scrapper.MainGsmeComAu(db) // deprecated
	wg.Add(3)
	go scrapper.MainGafcontrolComAu(db, &wg)
	// go scrapper.MainLegrandComAu(db)
	go scrapper.MainClevertronicsComAu(db, &wg)
	// go utils.RunPythonWithVenv("scraper-matelecaustralia-com-au.py", nil)
	// go utils.RunPythonWithVenv("scraper-martecaustralia-com-au.py", nil)
	go utils.RunPythonWithVenv("scraper-gsme-com-au.py", nil, &wg)
	wg.Wait()
}

func RunSchnap(db *sql.DB) {
	go Viewer()
	go curator.RunCurator(db)
	select {}
}

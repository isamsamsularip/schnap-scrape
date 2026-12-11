package scrapper

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"log"
	"strconv"
	"strings"
	"sync"

	utils "anu.xxx/colly/schnap/utils"

	"github.com/PuerkitoBio/goquery"
	"github.com/microcosm-cc/bluemonday"
)

type LegrandComAu struct {
	domain          string
	data            map[string]string
	base            string
	catPath         string
	detailPath      string
	titlePath       string
	skuPath         string
	descriptionPath string
	paginationPath  string
	imagePath       string
	brand           string
	maxConcurent    int
	db              *sql.DB
}

func (gsme LegrandComAu) getDocumentInfo(url string, detailData *utils.SafeMap) error {

	doc, err := utils.GetDocument(url)
	if err != nil {
		fmt.Println("error retrieve detail on "+url+": ", err)
		return err
	}

	var images []string
	var sku, description, imgs string

	sku = utils.Sanitize(doc.Find(gsme.skuPath).Text())

	desc, _ := doc.Find(gsme.descriptionPath).Html()
	description = utils.Sanitize(desc)

	doc.Find(gsme.imagePath).Each(func(i int, s *goquery.Selection) {
		im, _ := s.Attr("href")
		images = append(images, utils.SetLink(gsme.base, im))
	})

	imgs = strings.Join(images, ",")

	data := utils.DbData{}
	data.Source = url

	blue := bluemonday.NewPolicy()
	description = blue.AllowElements("p").Sanitize(description)

	data.Description = utils.Sanitize(description)
	data.Sku = utils.Sanitize(sku)
	data.Title = utils.Sanitize(doc.Find(gsme.titlePath).Text())
	data.Images = imgs
	data.Brand = gsme.brand
	data.Synced = 0

	json, err := json.Marshal(data)
	if err == nil {
		detailData.Set(url, string(json))
	} else {
		fmt.Println(err)
	}

	return err
}

func (gsme LegrandComAu) collectCategoryLinks(url string, urls *utils.SafeMap, wg *sync.WaitGroup) {
	defer wg.Done()
	var err error
	fmt.Println("collect detail List: ", url)
	doc, err := utils.GetDocument(url)
	if err == nil {
		p := len(urls.Data)
		x := 0
		temp := utils.NewSafeMap()
		doc.Find(gsme.detailPath).Each(func(i int, s *goquery.Selection) {
			href, _ := s.Attr("href")
			if _, exist := urls.Data[href]; exist {
				return
			}
			utils.Iterate(&x)
			temp.Set(href, href)
			urls.Set(href, href)
			fmt.Println("link collected from ", url, ": ", len(temp.Data))
		})

		currentList := gsme.retrieveListDetails(temp)

		fmt.Println("collecting category on ", url, "done, prep: ", p, ", add: ", x, " running link count:", len(urls.Data))

		batchStoreToDb(currentList.Data, gsme.db, gsme.domain)
		return
	}

	log.Println("cat_err: ", err)
}

func (gsme *LegrandComAu) SetEnv(db *sql.DB) {
	gsme.domain = "www.legrand.com.au"
	gsme.base = "https://ecat.legrand.com.au"
	gsme.catPath = "ul.level-1 a.level-1-trigger"
	gsme.detailPath = "a.product-link"

	gsme.titlePath = ".product-sheet-header h2"
	gsme.skuPath = ".product-sheet-header p.ref"
	gsme.paginationPath = ".pagination"
	gsme.descriptionPath = ".product-sheet-section .description-wrapper"
	gsme.imagePath = ".thumbnails a"
	gsme.brand = "Legrand"
	gsme.maxConcurent = 5
	gsme.db = db
}

func (gsme LegrandComAu) Scrape(db *sql.DB) {

	gsme.SetEnv(db)

	cats, err := gsme.retrieveListCategories("/category?id=9723-12680984")

	if err != nil {
		fmt.Println("get cats:", err)
		return
	}

	productList := gsme.getCategoryPageinatedProductList(cats)
	fmt.Println("done with paged cat page:", len(productList.Data))
	return

	// gsme.retrieveListDetails(productList)

	fmt.Println("total:", len(gsme.data))

	// batchStoreToDb(gsme.data, db, gsme.domain)
}

func (gsme *LegrandComAu) getCategoryPageinatedProductList(pagesContainList *utils.SafeMap) *utils.SafeMap {

	list := utils.NewSafeMap()
	wg := sync.WaitGroup{}
	for _, v := range pagesContainList.Data {
		wg.Add(1)
		gsme.collectCategoryLinks(v, list, &wg)
	}
	wg.Wait()
	return list
}

func (gsme *LegrandComAu) retrieveListCategories(suffix string) (catPageList *utils.SafeMap, err error) {
	catPageList = utils.NewSafeMap()
	target := gsme.base + suffix
	doc, err := utils.GetDocument(target)
	if err != nil {
		log.Println("error retrieve categories on "+target+": ", err)
		return
	}

	var x = 0
	var wg sync.WaitGroup
	doc.Find(gsme.catPath).Each(func(i int, s *goquery.Selection) {
		wg.Add(1)
		utils.Iterate(&x)

		href, _ := s.Attr("href")
		href = cleanupTabAndLine(utils.SetLink(gsme.base, href))
		gsme.collectingPagedCategoryLinks(href, catPageList, &wg)

	})
	wg.Wait()
	if x == 0 {
		fmt.Println("no cats found -- we probably broke it. see ", target)
	}

	fmt.Println(gsme.domain, " pagedPages: ", len(catPageList.Data))
	return
}

func cleanupTabAndLine(str string) string {
	str = strings.ReplaceAll(str, "\n", "")
	str = strings.ReplaceAll(str, " ", "")
	str = strings.ReplaceAll(str, "\t", "")
	return str
}

func (gsme *LegrandComAu) collectingPagedCategoryLinks(url string, catPageList *utils.SafeMap, wg *sync.WaitGroup) {
	defer wg.Done()
	var err error
	doc, err := utils.GetDocument(url)
	if err != nil {
		fmt.Println("error get paged cat page:", err)
		return
	}

	if err == nil {
		var x = 0
		doc.Find(gsme.paginationPath).First().Find("ul li a").Each(func(i int, s *goquery.Selection) {
			skip := ""
			if i > 0 {
				skip, _ = s.Parent().Attr("class")
			}
			href := url + "&pg=" + strconv.Itoa(x)
			if _, exist := catPageList.Data[href]; exist || skip != "" {
				return
			}

			utils.Iterate(&x)
			catPageList.Set(href, href)
		})

		if x == 0 {
			utils.Iterate(&x)
			catPageList.Set(url, url)
		}
		fmt.Println("cat ", url, " paged url: ", x)
		return
	}

	log.Println("paged_cat_err: ", err)
}

func (gsme *LegrandComAu) retrieveListDetails(pages *utils.SafeMap) *utils.SafeMap {
	x := 0
	errs := []error{}
	results := utils.NewSafeMap()
	waitChan := make(chan struct{}, gsme.maxConcurent)

	mapMutex := sync.RWMutex{}
	for _, v := range pages.Data {
		waitChan <- struct{}{}
		go func() {
			mapMutex.Lock()
			err := gsme.getDocumentInfo(utils.SetLink(gsme.base, v), results)
			if err != nil {
				errs = append(errs, err)
			}
			mapMutex.Unlock()
			<-waitChan
		}()
		utils.Iterate(&x)
	}

	for i := 0; i < cap(waitChan); i++ {
		waitChan <- struct{}{}
	}
	fmt.Print("loop done:", x, "\r\n")

	fmt.Println("err:", len(errs), "\r\n absorbed:", len(results.Data))
	for k, v := range results.Data {
		if gsme.data == nil {
			gsme.data = make(map[string]string)
		}
		if _, exist := gsme.data[k]; exist {
			continue
		}
		gsme.data[k] = v
	}
	return results

}

func MainLegrandComAu(db *sql.DB) {
	var c LegrandComAu
	c.Scrape(db)
}

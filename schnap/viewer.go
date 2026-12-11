package schnap

import (
	"html/template"
	"os"

	"anu.xxx/colly/app/http/controllers/api"
	"anu.xxx/colly/app/http/controllers/web"
	"anu.xxx/colly/app/http/middlewares"
	"anu.xxx/colly/app/utils"
	"github.com/gin-contrib/sessions"
	"github.com/gin-contrib/sessions/cookie"
	"github.com/gin-gonic/gin"
)

func Viewer() {
	var group gin.IRoutes
	r := gin.Default()

	store := cookie.NewStore([]byte("secret-key")) // Replace "secret-key" with your own secret key
	r.Use(sessions.Sessions("session-name", store))

	html := template.Must(template.New("").Delims("{{", "}}").Funcs(template.FuncMap{
		"nl2br":   utils.Nl2br,
		"in":      utils.In,
		"add":     utils.Add,
		"sub":     utils.Sub,
		"explode": utils.ExplodeFunc,
		"replace": utils.Replace,
	}).ParseFiles(utils.Filewalk()...))

	r.SetHTMLTemplate(html)
	r.Static("/assets", "./public/assets")
	r.Static("/images", "./public/images")

	r.Use(middlewares.AuthMiddleware())

	ctrl := web.ViewerController{}
	r.GET("", ctrl.Index())

	group = r.Group("/api/products")
	{
		ctrl := api.ProductController{}
		group.GET("", middlewares.AuthMiddleware(), ctrl.GetFindAll())
		group.GET("/:id", middlewares.AuthMiddleware(), ctrl.GetFind())
		group.POST("", middlewares.AuthMiddleware(), ctrl.PostInsert())
		group.PUT("/:id", middlewares.AuthMiddleware(), ctrl.PutUpdate())
	}

	group = r.Group("/index")
	{
		ctrl := web.ViewerController{}
		group.GET("/:id", ctrl.GetProduct())
	}

	group = r.Group("/api/chat")
	{
		ctrl := api.ChatGPTController{}
		group.POST("", ctrl.PostChat())
	}

	r.Run(":" + os.Getenv("SERVER_PORT"))
}

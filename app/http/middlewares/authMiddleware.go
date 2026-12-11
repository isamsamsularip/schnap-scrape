package middlewares

import (
	"github.com/gin-gonic/gin"
)

func AuthMiddleware() gin.HandlerFunc {
	return func(ctx *gin.Context) {
		// session := sessions.Default(ctx)

		// if session.Get("user.id").(int) < 1 {
		// 	ctx.Redirect(http.StatusFound, "/auth")
		// }

		ctx.Next()
	}
}

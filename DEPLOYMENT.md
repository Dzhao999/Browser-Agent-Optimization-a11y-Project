# Deployment Guide

This guide covers deploying the A11y web application. The recommended setup is:
- **Backend**: Render (Python/Flask with Playwright)
- **Frontend**: Vercel (Next.js native support)

## Architecture

The application consists of:
- **Backend**: Python Flask API with Playwright for browser automation
- **Frontend**: Next.js web interface for running tests

## Backend Deployment (Render)

### Option 1: Docker Deployment (Recommended)

1. **Create a new Web Service on Render**
   - Connect your GitHub repository
   - Choose "Docker" as the environment
   - Set the following configuration:

2. **Environment Variables**
   ```
   OPENAI_API_KEY=your_openai_api_key_here
   PORT=8000
   ```

3. **Build Command**
   ```
   docker build -t a11y-backend .
   ```

4. **Start Command**
   ```
   docker run -p $PORT:8000 a11y-backend
   ```

5. **Advanced Settings**
   - **Plan**: Free (for testing) or Paid (for production)
   - **Region**: Choose closest to your users
   - **Branch**: `main` or your deployment branch

### Option 2: Traditional Python Deployment

1. **Create a new Web Service on Render**
   - Connect your GitHub repository
   - Choose "Python" as the environment
   - Set the following configuration:

2. **Build Command**
   ```bash
   pip install setuptools wheel && pip install -r requirements_backend.txt && playwright install --with-deps
   ```

3. **Start Command**
   ```bash
   python backend_api.py
   ```

4. **Environment Variables**
   ```
   OPENAI_API_KEY=your_openai_api_key_here
   PORT=8000
   ```

5. **Advanced Settings**
   - **Plan**: Free (for testing) or Paid (for production)
   - **Region**: Choose closest to your users
   - **Branch**: `main` or your deployment branch

## Frontend Deployment

### Option 1: Vercel (Recommended for Next.js)

Vercel provides the best experience for Next.js applications with native support and no static export limitations.

#### 1.1 Install Vercel CLI
```bash
npm i -g vercel
```

#### 1.2 Configure Next.js for Vercel
The `next.config.js` file is already configured for Vercel deployment (static export settings are commented out).

#### 1.3 Deploy to Vercel
```bash
# From the root directory of your project
vercel
```

Follow the prompts:
- **Set up and deploy**: Yes
- **Which scope**: Choose your account
- **Link to existing project**: No
- **Project name**: `a11y-frontend` (or any name)
- **Directory**: `./` (root directory)
- **Override settings**: No

#### 1.4 Configure Environment Variables
1. Go to [Vercel Dashboard](https://vercel.com/dashboard)
2. Select your project
3. Go to Settings → Environment Variables
4. Add:
   ```
   Name: NEXT_PUBLIC_API_URL
   Value: https://your-render-backend.onrender.com
   Environment: Production (and Preview if you want)
   ```

#### 1.5 Redeploy
```bash
vercel --prod
```

### Option 2: Render Static Site

If you prefer to keep everything on Render, you can deploy the frontend as a static site.

#### 2.1 Configure Next.js for Static Export
Update `next.config.js` to enable static export:

```javascript
/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  swcMinify: true,
  // For Render static site deployment
  output: 'export',
  trailingSlash: true,
  images: {
    unoptimized: true
  },
  // Disable server-side features since we're using static export
  experimental: {
    appDir: false
  },
  async headers() {
    return [
      {
        source: '/api/:path*',
        headers: [
          { key: 'Access-Control-Allow-Origin', value: '*' },
          { key: 'Access-Control-Allow-Methods', value: 'GET, POST, PUT, DELETE, OPTIONS' },
          { key: 'Access-Control-Allow-Headers', value: 'Content-Type' },
        ],
      },
    ]
  },
}

module.exports = nextConfig
```

#### 2.2 Create Static Site on Render
1. **Create a new Static Site on Render**
   - Connect your GitHub repository
   - Set the following configuration:

2. **Build Command**
   ```bash
   npm install && npm run build
   ```

3. **Publish Directory**
   ```
   out
   ```

4. **Environment Variables**
   ```
   NEXT_PUBLIC_API_URL=https://your-backend-service.onrender.com
   ```

## Testing Your Deployment

### 1. Test Backend
Visit your backend URL + `/health`:
```
https://your-backend-name.onrender.com/health
```
You should see: `{"status": "healthy", "message": "Python backend is running"}`

### 2. Test Frontend
Visit your frontend URL and:
- Verify the page loads correctly
- Click "Run JSON Test" or "Run Accessibility Tree Test"
- Check that results are displayed
- Verify download links work

### 3. Test Integration
- Run a test from the frontend
- Check that it communicates with the backend
- Verify results are returned and displayed

## Troubleshooting

### Common Issues

1. **Playwright Dependencies Warning**
   - This warning appears when system libraries are missing
   - The Docker deployment includes all necessary dependencies
   - For traditional deployment, the build command installs Playwright with `--with-deps`

2. **Python 3.13 Compatibility Issues**
   - Use Python 3.11 as specified in `runtime.txt`
   - Docker deployment uses Python 3.11 by default

3. **Build Failures**
   - Ensure all dependencies are in `requirements_backend.txt`
   - Check that `setuptools` and `wheel` are installed first
   - Use Docker deployment for most reliable builds

4. **API Connection Issues**
   - Verify the `NEXT_PUBLIC_API_URL` environment variable is set correctly
   - Check that the backend service is running and accessible
   - Ensure CORS is properly configured

5. **Vercel Deployment Issues**
   - Make sure you're in the root directory when running `vercel`
   - Check that `next.config.js` doesn't have static export enabled
   - Verify environment variables are set in Vercel dashboard

6. **Render Static Site Issues**
   - Ensure `next.config.js` has `output: 'export'` enabled
   - Check that build command includes `npm run build`
   - Verify publish directory is set to `out`

### Performance Considerations

1. **Free Tier Limitations**
   - Render free tier has limited resources
   - Browser automation can be resource-intensive
   - Consider upgrading to paid plan for production use

2. **Cold Starts**
   - Free tier services may have cold start delays
   - Paid plans provide better performance

3. **Memory Usage**
   - Playwright browsers require significant memory
   - Monitor memory usage and adjust plan if needed

## Cost Estimation

### Free Tier
- **Backend (Render)**: 750 hours/month
- **Frontend (Vercel)**: Unlimited hosting
- **Frontend (Render)**: Unlimited static hosting
- **Total**: Free

### Paid Plans
- **Backend (Render)**: $7/month (Starter) to $25/month (Standard)
- **Frontend (Vercel)**: Free (generous free tier)
- **Frontend (Render)**: Free (static hosting)
- **Total**: $7-25/month

## Recommendation: Vercel + Render

**Recommended Setup:**
- **Backend**: Render (Docker deployment)
- **Frontend**: Vercel

**Why this combination:**
1. **Best of both worlds**: Render excels at Python/Flask, Vercel excels at Next.js
2. **No limitations**: Vercel supports full Next.js features (no static export needed)
3. **Better development**: Vercel provides better debugging and preview deployments
4. **Future-proof**: Easy to add API routes or server-side features later
5. **Performance**: Both platforms are optimized for their respective technologies

## Alternative Deployment Options

### Railway
- Similar to Render but with different pricing
- Good for Python applications
- Automatic deployments from GitHub

### Heroku
- More expensive but very reliable
- Good documentation and support
- Requires credit card for verification

### DigitalOcean App Platform
- Competitive pricing
- Good performance
- More control over infrastructure

## Production Recommendations

1. **Use Docker Deployment for Backend**
   - Most reliable and consistent
   - Handles all dependencies automatically
   - Easier to debug and maintain

2. **Use Vercel for Frontend**
   - Native Next.js support
   - Better development experience
   - Automatic deployments and previews

3. **Upgrade to Paid Plan**
   - Better performance and reliability
   - No cold start delays
   - More resources for browser automation

4. **Monitor Usage**
   - Track API calls and costs
   - Monitor memory and CPU usage
   - Set up alerts for errors

5. **Security**
   - Use environment variables for sensitive data
   - Enable HTTPS (automatic on both platforms)
   - Regular dependency updates

## Monitoring and Logs

### Backend Monitoring
1. **Render Dashboard**: Monitor service status and logs
2. **Health checks**: Monitor `/health` endpoint
3. **Error tracking**: Check logs for Playwright or API errors

### Frontend Monitoring
1. **Vercel Dashboard**: Monitor deployments and performance
2. **Analytics**: Built-in performance monitoring
3. **Error tracking**: Automatic error reporting

## Security

### Environment Variables
- Store sensitive data in environment variables
- Never commit API keys to version control
- Use different keys for development and production

### CORS Configuration
- Backend is configured to allow cross-origin requests
- Frontend can communicate with backend API
- Consider restricting CORS origins in production

### HTTPS
- Both Render and Vercel provide automatic HTTPS
- No additional configuration needed 
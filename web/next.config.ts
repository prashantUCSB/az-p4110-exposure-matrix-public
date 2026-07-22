import type { NextConfig } from 'next'

const nextConfig: NextConfig = {
  // Allow images from the FastAPI Railway domain once deployed
  images: {
    remotePatterns: [],
  },
}

export default nextConfig

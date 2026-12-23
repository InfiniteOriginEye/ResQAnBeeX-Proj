/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  transpilePackages: [
    '@resqanbeex/auth-guard',
    '@resqanbeex/schemas',
    '@resqanbeex/ui-design-system'
  ]
};

export default nextConfig;

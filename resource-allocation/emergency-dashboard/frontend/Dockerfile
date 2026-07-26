# node:14 went end-of-life in 2023 and cannot build the current react-scripts 5 /
# React 18 toolchain this app now uses.
FROM node:20

WORKDIR /app

COPY package.json ./
COPY package-lock.json ./

RUN npm install

COPY . .

CMD ["npm", "start"]
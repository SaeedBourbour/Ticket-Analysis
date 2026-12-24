import { PrismaClient } from "@prisma/client";

const prisma = new PrismaClient();
const users = await prisma.user.findMany({
  select: {
    username: true,
    authSource: true,
    isAdmin: true,
    isActive: true,
    passwordHash: true,
  },
});
console.log(
  users.map((u) => ({
    ...u,
    hasPassword: Boolean(u.passwordHash),
    passwordHash: undefined,
  }))
);
await prisma.$disconnect();

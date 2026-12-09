function f = rosenbrock(x)
  % Rosenbrock's banana function (a function file used by xoptim.m)
  f = 100*(x(2) - x(1)^2)^2 + (1 - x(1))^2;
end

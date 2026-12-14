function varargout = colormap (varargin)
  % stand-in for reference runs of octave-to-fortran: draws nothing
  varargout = cell (1, nargout);
  for k = 1:nargout
    varargout{k} = zeros (64, 3);
  end
end
